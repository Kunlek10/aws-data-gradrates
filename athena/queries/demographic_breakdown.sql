-- Graduation rates by demographic group and year
SELECT
    year,
    demographic_group,
    ROUND(AVG(grad_rate), 2)    AS avg_grad_rate,
    ROUND(MIN(grad_rate), 2)    AS min_grad_rate,
    ROUND(MAX(grad_rate), 2)    AS max_grad_rate,
    SUM(cohort_count)           AS total_cohort
FROM tx_graduation_rates_db.curated_demographic_summary
GROUP BY year, demographic_group
ORDER BY year, demographic_group
