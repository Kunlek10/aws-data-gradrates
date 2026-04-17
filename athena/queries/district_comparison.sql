-- District-level graduation rates for the most recent year (minimum cohort 25)
SELECT
    district_id,
    district_name,
    county_name,
    region_number,
    ROUND(grad_rate_total, 2)  AS grad_rate_total,
    ROUND(grad_rate_hisp, 2)   AS grad_rate_hispanic,
    ROUND(grad_rate_afam, 2)   AS grad_rate_african_american,
    ROUND(grad_rate_white, 2)  AS grad_rate_white,
    ROUND(grad_rate_econ, 2)   AS grad_rate_econ_disadvantaged,
    cohort_size
FROM tx_graduation_rates_db.curated_grad_by_district
WHERE year = (SELECT MAX(year) FROM tx_graduation_rates_db.curated_grad_by_district)
  AND cohort_size >= 25
ORDER BY grad_rate_total DESC
