select 
customer_id, 
customer_name ,
email, 
age ,
CASE 
when age <25 then 'GENZ' 
when age<40 then 'Millenial'
when age<55 then 'GENX'
when age is null then 'Unknown'
else 'Boomer' end as age_segment, 
gender,
marital_status,
occupation,
income_band,
education,
family_size,
 from {{ref('stg_users')}}