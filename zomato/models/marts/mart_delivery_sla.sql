select
    city,
    hour(order_timestamp::timestamp_ntz) as order_hour,
    count(*) as delivered_orders,
    median(delivery_time_min) as p50_delivery_min,
    round(div0(count_if(delivery_time_min > 45), count(*)), 4) as late_rate
from {{ ref('fct_orders') }}
where is_delivered
group by 1, 2
