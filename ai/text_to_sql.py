import os
import re
import json
import pandas as pd
import streamlit as st
import snowflake.connector

from google import genai
from google.genai import types
from dotenv import load_dotenv

load_dotenv()

MODEL = "gemini-3.5-flash-lite"

FORBIDDEN_WORDS = [
    "drop", "delete", "truncate", "alter", "update",
    "insert", "create", "replace", "grant", "revoke"
]

EXAMPLE_QUESTIONS = [
    "Top 10 cities by GMV",
    "Which cuisine has the most orders?",
    "Average delivery time by city, worst first",
    "Cancel rate by payment method"
]

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY")
)

SCHEMA = """
Tables available in Snowflake.
Use bare table names, no database or schema prefix.

FCT_ORDERS(
    order_id, order_timestamp, order_date, customer_id, restaurant_id,
    city, cuisine, payment_method, order_status, is_delivered,
    items_count, sales_qty, subtotal, discount, delivery_fee, gst,
    sales_amount, customer_rating, delivery_time_min
)

DIM_RESTAURANTS(
    restaurant_id, restaurant_name, city, cuisine,
    rating, rating_count, cost_for_two
)

DIM_CUSTOMER(
    customer_id, customer_name, age, age_segment, gender,
    marital_status, occupation, income_band, education, family_size
)

MART_DAILY_CITY_REVENUE(
    order_date, city, orders, delivered_orders, cancel_rate, gmv, aov
)

MART_RESTAURANT_PERFORMANCE(
    restaurant_id, restaurant_name, city, cuisine,
    orders, revenue, avg_customer_rating, avg_delivery_min
)

MART_DELIVERY_SLA(
    city, order_hour, delivered_orders,
    p50_delivery_min, late_rate
)

MART_REVIEW_INSIGHTS(
    city, topic, sentiment_label, reviews,
    avg_sentiment_score, avg_star_rating, flagged_issues
)

Note:
- GMV means delivered revenue.
- Prefer MART tables when they fit the question.
"""

SYSTEM_PROMPT = f"""
You are a Snowflake SQL expert.

Generate ONE read-only SQL query answering the user's question.

Rules:
1. SELECT queries only.
2. Never modify database objects or data.
3. Use bare table names.
4. Add LIMIT 100 or less unless the question asks
   for a single aggregate result.
5. Use only the tables and columns provided.
6. Do not invent columns or tables.
7. Return valid JSON only.

Exact output format:
{{"sql": "SELECT ..."}}

{SCHEMA}
"""


# -----------------------------------
# 1. Snowflake connection
# -----------------------------------

@st.cache_resource
def get_connection():

    conn = snowflake.connector.connect(
        account=os.getenv("SNOWFLAKE_ACCOUNT"),
        user=os.getenv("SNOWFLAKE_USER"),
        password=os.getenv("SNOWFLAKE_PASSWORD"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE"),
        database=os.getenv("SNOWFLAKE_DATABASE"),
        schema="MARTS",
        role="REPORTER_ROLE",  # SELECT only, see snowflake/reporter_role.sql
        session_parameters={"STATEMENT_TIMEOUT_IN_SECONDS": 60},
    )

    # Stop the user's other roles from adding privileges to this session
    conn.cursor().execute("USE SECONDARY ROLES NONE")

    return conn


# -----------------------------------
# 2. Generate SQL using Gemini
# -----------------------------------

def generate_sql(question):

    response = client.models.generate_content(
        model=MODEL,
        contents=question,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            temperature=0,
            response_mime_type="application/json",
            response_schema={
                "type": "OBJECT",
                "properties": {
                    "sql": {
                        "type": "STRING"
                    }
                },
                "required": ["sql"]
            }
        )
    )

    answer = json.loads(response.text)

    sql = answer["sql"].strip()

    sql = sql.replace("ZOMATO.MARTS.", "")
    sql = sql.replace("ZOMATO.", "")

    return sql.rstrip(";")


# -----------------------------------
# 3. Validate SQL
# -----------------------------------

def is_safe(sql):

    lowered = sql.lower().strip()

    if not (
        lowered.startswith("select")
        or lowered.startswith("with")
    ):
        return False

    # Only allow one SQL statement
    if ";" in lowered:
        return False

    # Reject SQL comments
    if "--" in lowered or "/*" in lowered:
        return False

    # Reject forbidden SQL keywords
    for word in FORBIDDEN_WORDS:

        pattern = rf"\b{re.escape(word)}\b"

        if re.search(pattern, lowered):
            return False

    return True


# -----------------------------------
# 4. Execute SQL in Snowflake
# -----------------------------------

def run_query(sql):

    conn = get_connection()

    cursor = conn.cursor()

    try:
        df = cursor.execute(sql).fetch_pandas_all()
        return df

    finally:
        cursor.close()


# -----------------------------------
# 5. Streamlit interface
# -----------------------------------

st.title("Chat with your Zomato Data")

st.caption(
    f"Ask in English | Gemini generates SQL | "
    f"Snowflake executes it | Model: {MODEL}"
)

with st.sidebar:

    st.header("Example Questions")

    for q in EXAMPLE_QUESTIONS:
        st.markdown(f"- {q}")


question = st.text_input(
    "Enter your question here",
    placeholder="e.g. Top 10 restaurants by revenue in Bangalore"
)


if question:

    try:

        with st.spinner("Gemini is generating SQL..."):

            sql = generate_sql(question)

        st.subheader("Generated SQL")

        st.code(sql, language="sql")

        if not is_safe(sql):

            st.error(
                "Generated SQL is not safe to execute."
            )

        else:

            with st.spinner("Executing query in Snowflake..."):

                df = run_query(sql)

            st.success(
                f"{len(df)} rows returned"
            )

            st.dataframe(
                df,
                hide_index=True
            )

            if (
                len(df.columns) == 2
                and pd.api.types.is_numeric_dtype(df.iloc[:, 1])
            ):

                st.subheader("Visualization")

                st.bar_chart(
                    df,
                    x=df.columns[0],
                    y=df.columns[1]
                )

    except Exception as e:

        st.error(f"Error: {e}")
