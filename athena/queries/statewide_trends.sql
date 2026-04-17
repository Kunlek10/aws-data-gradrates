-- Statewide average graduation rates by year and demographic group (2020-2025)
SELECT
    year,
    ROUND(AVG(grad_rate_total), 2)  AS avg_state_grad_rate,
    ROUND(AVG(grad_rate_afam), 2)   AS avg_african_american,
    ROUND(AVG(grad_rate_hisp), 2)   AS avg_hispanic,
    ROUND(AVG(grad_rate_white), 2)  AS avg_white,
    ROUND(AVG(grad_rate_econ), 2)   AS avg_economically_disadvantaged,
    ROUND(AVG(grad_rate_el), 2)     AS avg_english_learner,
    COUNT(DISTINCT district_id)     AS districts_reporting
FROM tx_graduation_rates_db.curated_grad_by_district
WHERE grad_rate_total IS NOT NULL
GROUP BY year
ORDER BY year
