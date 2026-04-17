-- Year-over-year graduation rate delta per district (latest two available years)
WITH ranked_years AS (
    SELECT DISTINCT year,
           RANK() OVER (ORDER BY year DESC) AS yr_rank
    FROM tx_graduation_rates_db.curated_grad_by_district
),
latest AS (SELECT year FROM ranked_years WHERE yr_rank = 1),
prior  AS (SELECT year FROM ranked_years WHERE yr_rank = 2)
SELECT
    curr.district_id,
    curr.district_name,
    curr.region_number,
    curr.year                                             AS current_year,
    ROUND(curr.grad_rate_total, 2)                        AS current_rate,
    prev.year                                             AS prior_year,
    ROUND(prev.grad_rate_total, 2)                        AS prior_rate,
    ROUND(curr.grad_rate_total - prev.grad_rate_total, 2) AS yoy_change
FROM tx_graduation_rates_db.curated_grad_by_district curr
JOIN tx_graduation_rates_db.curated_grad_by_district prev
  ON curr.district_id = prev.district_id
 AND curr.year = (SELECT year FROM latest)
 AND prev.year = (SELECT year FROM prior)
ORDER BY yoy_change DESC
