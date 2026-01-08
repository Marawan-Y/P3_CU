/*
Vehicle Production Sequence Optimization - SQL Script
=======================================================

This SQL script provides database operations for:
1. Loading/staging vehicle data
2. Querying paint distribution
3. Creating optimized production sequences (helper functions)
4. Updating production sequences in the database

Note: The main optimization logic is implemented in Python using MILP.
This SQL script provides data loading and querying capabilities.

Database Compatibility: PostgreSQL (can be adapted for MySQL/SQL Server)
*/

-- ============================================================================
-- 1. CREATE STAGING TABLE
-- ============================================================================

CREATE TABLE IF NOT EXISTS vehicle_staging (
    vin VARCHAR(50) PRIMARY KEY,
    country VARCHAR(10),
    stage VARCHAR(50),
    wheels VARCHAR(10),
    paint VARCHAR(10) NOT NULL,
    autopilot_firmware VARCHAR(10),
    seats VARCHAR(10),
    location VARCHAR(255),
    is_available_for_match INTEGER,
    production_sequence INTEGER,
    planned_ga_in_datetime TIMESTAMP
);

-- ============================================================================
-- 2. DATA LOADING FUNCTION (Example for CSV import)
-- ============================================================================

-- PostgreSQL: Load from CSV file
-- COPY vehicle_staging FROM '/path/to/vehicle_data.csv' 
--     WITH (FORMAT csv, HEADER true, DELIMITER ',');

-- MySQL alternative:
-- LOAD DATA LOCAL INFILE '/path/to/vehicle_data.csv'
-- INTO TABLE vehicle_staging
-- FIELDS TERMINATED BY ',' ENCLOSED BY '"'
-- LINES TERMINATED BY '\n'
-- IGNORE 1 ROWS;

-- ============================================================================
-- 3. ANALYSIS QUERIES
-- ============================================================================

-- Query 1: Number of unique paint options
SELECT 
    COUNT(DISTINCT paint) AS num_unique_paints
FROM vehicle_staging;

-- Query 2: Paint distribution analysis
SELECT 
    paint,
    COUNT(*) AS vehicle_count,
    COUNT(*) * 100.0 / (SELECT COUNT(*) FROM vehicle_staging) AS percentage,
    FLOOR(COUNT(*) / 20.0) AS full_batches_20,
    COUNT(*) % 20 AS remainder_vehicles,
    CEIL(COUNT(*) / 20.0) AS total_batches_needed
FROM vehicle_staging
GROUP BY paint
ORDER BY paint;

-- Query 3: Total batches needed
SELECT 
    SUM(CEIL(COUNT(*) / 20.0)) AS total_batches_needed
FROM vehicle_staging
GROUP BY paint;

-- ============================================================================
-- 4. CREATE OPTIMIZED PRODUCTION SEQUENCE TABLE
-- ============================================================================

CREATE TABLE IF NOT EXISTS vehicle_optimized (
    vin VARCHAR(50) PRIMARY KEY,
    paint VARCHAR(10) NOT NULL,
    production_sequence INTEGER NOT NULL,
    batch_id INTEGER,
    planned_ga_in_datetime TIMESTAMP,
    original_production_sequence INTEGER,
    original_datetime TIMESTAMP,
    -- Keep all original columns
    country VARCHAR(10),
    stage VARCHAR(50),
    wheels VARCHAR(10),
    autopilot_firmware VARCHAR(10),
    seats VARCHAR(10),
    location VARCHAR(255),
    is_available_for_match INTEGER
);

-- ============================================================================
-- 5. HELPER FUNCTIONS FOR BATCH ASSIGNMENT
-- ============================================================================

-- Function to assign batch IDs based on paint groups
-- This is a simplified SQL version. Full optimization requires MILP (Python).

CREATE OR REPLACE FUNCTION assign_batches_simple()
RETURNS TABLE (
    vin VARCHAR(50),
    paint VARCHAR(10),
    batch_id INTEGER,
    position_in_batch INTEGER
) AS $$
DECLARE
    batch_counter INTEGER := 1;
    batch_size INTEGER := 20;
    current_paint VARCHAR(10);
    position_counter INTEGER := 0;
BEGIN
    -- Simple sequential assignment: group by paint, assign in batches of 20
    FOR vin, paint, position_in_batch IN
        SELECT 
            v.vin,
            v.paint,
            ROW_NUMBER() OVER (PARTITION BY v.paint ORDER BY v.production_sequence) - 1 AS position_in_batch
        FROM vehicle_staging v
        ORDER BY v.paint, v.production_sequence
    LOOP
        -- Calculate batch ID: every 20 vehicles of same paint = new batch
        batch_id := FLOOR(position_in_batch / batch_size) + 1;
        
        RETURN NEXT;
    END LOOP;
    
    RETURN;
END;
$$ LANGUAGE plpgsql;

-- ============================================================================
-- 6. UPDATE PRODUCTION SEQUENCE FROM OPTIMIZED TABLE
-- ============================================================================

-- Update the staging table with optimized sequence
UPDATE vehicle_staging vs
SET 
    production_sequence = vo.production_sequence,
    planned_ga_in_datetime = vo.planned_ga_in_datetime
FROM vehicle_optimized vo
WHERE vs.vin = vo.vin;

-- ============================================================================
-- 7. METRICS AND REPORTING QUERIES
-- ============================================================================

-- Query: Paint changeover count
WITH paint_sequence AS (
    SELECT 
        vin,
        paint,
        production_sequence,
        LAG(paint) OVER (ORDER BY production_sequence) AS prev_paint
    FROM vehicle_optimized
    ORDER BY production_sequence
)
SELECT 
    COUNT(*) AS total_changeovers
FROM paint_sequence
WHERE prev_paint IS NOT NULL AND paint != prev_paint;

-- Query: Paint distribution per 100 units
SELECT 
    paint,
    COUNT(*) AS vehicle_count,
    ROUND(COUNT(*) * 100.0 / (SELECT COUNT(*) FROM vehicle_optimized), 2) AS per_100_units
FROM vehicle_optimized
GROUP BY paint
ORDER BY paint;

-- Query: Batch statistics by paint
SELECT 
    paint,
    batch_id,
    COUNT(*) AS vehicles_in_batch,
    MIN(production_sequence) AS first_sequence,
    MAX(production_sequence) AS last_sequence
FROM vehicle_optimized
GROUP BY paint, batch_id
ORDER BY paint, batch_id;

-- Query: Level-loading analysis (paint distribution across batches)
WITH batch_ranges AS (
    SELECT 
        paint,
        MIN(batch_id) AS first_batch,
        MAX(batch_id) AS last_batch,
        COUNT(DISTINCT batch_id) AS num_batches,
        MAX(batch_id) - MIN(batch_id) + 1 AS batch_span
    FROM vehicle_optimized
    GROUP BY paint
)
SELECT 
    paint,
    num_batches,
    first_batch,
    last_batch,
    batch_span,
    CASE 
        WHEN batch_span > num_batches THEN 'Not level-loaded'
        ELSE 'Level-loaded'
    END AS load_status
FROM batch_ranges
ORDER BY paint;

-- ============================================================================
-- 8. VALIDATION QUERIES
-- ============================================================================

-- Check for duplicate VINs
SELECT 
    vin,
    COUNT(*) AS occurrence_count
FROM vehicle_staging
GROUP BY vin
HAVING COUNT(*) > 1;

-- Check for duplicate production sequences (should be none after optimization)
SELECT 
    production_sequence,
    COUNT(*) AS occurrence_count
FROM vehicle_optimized
GROUP BY production_sequence
HAVING COUNT(*) > 1;

-- Check for gaps in production sequence
WITH sequence_gaps AS (
    SELECT 
        production_sequence,
        LAG(production_sequence) OVER (ORDER BY production_sequence) AS prev_sequence
    FROM vehicle_optimized
)
SELECT 
    prev_sequence + 1 AS gap_start,
    production_sequence - 1 AS gap_end,
    production_sequence - prev_sequence - 1 AS gap_size
FROM sequence_gaps
WHERE prev_sequence IS NOT NULL AND production_sequence - prev_sequence > 1;

-- Check batch sizes (should be <= 20, last batch may be smaller)
SELECT 
    batch_id,
    paint,
    COUNT(*) AS batch_size
FROM vehicle_optimized
GROUP BY batch_id, paint
HAVING COUNT(*) > 20
ORDER BY batch_id;

-- ============================================================================
-- 9. EXAMPLE: COMPLETE OPTIMIZATION WORKFLOW
-- ============================================================================

/*
-- Step 1: Load data into staging
COPY vehicle_staging FROM '/path/to/vehicle_data.csv' WITH (FORMAT csv, HEADER true);

-- Step 2: Run Python optimization script to populate vehicle_optimized table
-- (This would be done via Python script that connects to database)

-- Step 3: Validate results
SELECT COUNT(*) FROM vehicle_staging;
SELECT COUNT(*) FROM vehicle_optimized;
SELECT COUNT(DISTINCT vin) FROM vehicle_optimized;

-- Step 4: Update staging table with optimized sequence
UPDATE vehicle_staging vs
SET 
    production_sequence = vo.production_sequence,
    planned_ga_in_datetime = vo.planned_ga_in_datetime
FROM vehicle_optimized vo
WHERE vs.vin = vo.vin;

-- Step 5: Generate report
SELECT 
    'Question 1: How many unique paint options are available?' AS question,
    COUNT(DISTINCT paint)::TEXT AS answer
FROM vehicle_staging

UNION ALL

SELECT 
    'Total changeovers' AS question,
    (SELECT COUNT(*)::TEXT
     FROM (
         SELECT 
             paint,
             LAG(paint) OVER (ORDER BY production_sequence) AS prev_paint
         FROM vehicle_optimized
     ) t
     WHERE prev_paint IS NOT NULL AND paint != prev_paint) AS answer;
*/

-- ============================================================================
-- 10. CLEANUP (Optional)
-- ============================================================================

-- Drop staging table if needed
-- DROP TABLE IF EXISTS vehicle_staging;

-- Drop optimized table if needed
-- DROP TABLE IF EXISTS vehicle_optimized;

-- Drop function if needed
-- DROP FUNCTION IF EXISTS assign_batches_simple();
