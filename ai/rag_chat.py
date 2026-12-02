
import os
import numpy as np
import pandas as pd
import streamlit as st
import snowflake.connector

from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()

# Models
EMBEDDING_MODEL = "gemini-embedding-001"
CHAT_MODEL = "gemini-3.5-flash-lite"

NEW_REVIEWS = 500
TOP_K = 5
CACHE_FILE = "gemini_review_embeddings.parquet"

# Gemini client
client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)


# -----------------------------------
# 1. Read reviews from Snowflake
# -----------------------------------

def read_reviews_from_snowflake():

    conn = snowflake.connector.connect(
        account=os.getenv("SNOWFLAKE_ACCOUNT"),
        user=os.getenv("SNOWFLAKE_USER"),
        password=os.getenv("SNOWFLAKE_PASSWORD"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE"),
        database=os.getenv("SNOWFLAKE_DATABASE"),
        schema=os.getenv("SNOWFLAKE_SCHEMA"),
    )

    try:
        query = f"""
            SELECT REVIEW_ID, CITY, RATING, COMMENT
            FROM ZOMATO.STAGING.STG_REVIEWS
            SAMPLE ({NEW_REVIEWS} ROWS)
        """

        df = conn.cursor().execute(query).fetch_pandas_all()

    finally:
        conn.close()

    df.columns = [col.lower() for col in df.columns]

    df = df.dropna(subset=["comment"])
    df["comment"] = df["comment"].astype(str)

    return df


# -----------------------------------
# 2. Generate Gemini embeddings
# -----------------------------------

def embed(texts, task_type):

    embeddings = []

    # Process in batches
    for i in range(0, len(texts), 100):

        batch = texts[i:i + 100]

        response = client.models.embed_content(
            model=EMBEDDING_MODEL,
            contents=batch,
            config=types.EmbedContentConfig(
                task_type=task_type
            )
        )

        embeddings.extend(
            [item.values for item in response.embeddings]
        )

    return embeddings


# -----------------------------------
# 3. Load reviews and cache embeddings
# -----------------------------------

@st.cache_data
def load_reviews():

    if os.path.exists(CACHE_FILE):
        return pd.read_parquet(CACHE_FILE)

    df = read_reviews_from_snowflake()

    if df.empty:
        return df

    print("Generating Gemini embeddings for reviews...")

    df["embedding"] = embed(
        df["comment"].tolist(),
        task_type="RETRIEVAL_DOCUMENT"
    )

    df.to_parquet(CACHE_FILE)

    return df


# -----------------------------------
# 4. Streamlit UI
# -----------------------------------

st.title("Chat with your Zomato Reviews")

st.caption(
    f"Searching {NEW_REVIEWS} reviews | "
    f"Answering with {CHAT_MODEL}"
)


# -----------------------------------
# 5. Cosine similarity
# -----------------------------------

def cosine_similarity(vec_a, vec_b):

    denominator = (
        np.linalg.norm(vec_a) * np.linalg.norm(vec_b)
    )

    if denominator == 0:
        return 0.0

    return np.dot(vec_a, vec_b) / denominator


# -----------------------------------
# 6. Retrieve similar reviews
# -----------------------------------

def find_similar_reviews(question, df):

    question_vector = embed(
        [question],
        task_type="RETRIEVAL_QUERY"
    )[0]

    scores = []

    for review_vector in df["embedding"]:

        scores.append(
            cosine_similarity(
                question_vector,
                np.array(review_vector)
            )
        )

    df = df.copy()
    df["score"] = scores

    return df.nlargest(TOP_K, "score")


# -----------------------------------
# 7. Ask Gemini using retrieved reviews
# -----------------------------------

def ask_llm(question, top_reviews):

    context = ""

    for _, row in top_reviews.iterrows():

        context += (
            f"City: {row['city']}, "
            f"Rating: {row['rating']} stars\n"
            f"Review: {row['comment']}\n\n"
        )

    system_prompt = """
    You are an assistant analyzing customer reviews
    for a food delivery application.

    Answer ONLY using the customer reviews provided.

    Instructions:
    - Be concise and specific.
    - Identify common patterns when possible.
    - Do not invent information.
    - If the reviews do not contain enough information,
      explicitly say so.
    """

    user_prompt = f"""
    Question: {question}

    Retrieved Customer Reviews:
    {context}
    """

    response = client.models.generate_content(
        model=CHAT_MODEL,
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_prompt,
            temperature=0.2
        )
    )

    return response.text


# -----------------------------------
# 8. Main application
# -----------------------------------

review_df = load_reviews()

if review_df.empty:

    st.warning("No reviews found in Snowflake.")

else:

    question = st.text_input(
        "Ask a question about your reviews:",
        placeholder="e.g. What are the most common complaints about delivery?"
    )

    if question:

        with st.spinner("Searching reviews and generating answer..."):

            top_reviews = find_similar_reviews(
                question,
                review_df
            )

            answer = ask_llm(
                question,
                top_reviews
            )

        st.markdown("### Answer")

        st.write(answer)

        with st.expander("Reviews used to build this answer"):

            st.dataframe(
                top_reviews[
                    ["city", "rating", "comment", "score"]
                ],
                hide_index=True
            )
