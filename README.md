# Vehicle Production Sequence Optimizer

This solution optimizes vehicle production sequence to minimize paint shop changeovers and level-load paint usage across time using Mixed Integer Programming (MILP).

## Files

1. **optimize_production_sequence.py** - Main Python script with MILP optimization
2. **vehicle_optimization.sql** - SQL scripts for data loading, staging, and reporting
3. **requirements.txt** - Python dependencies

## Requirements

- Python 3.8+
- PostgreSQL (for SQL scripts, or adapt for your database)

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Python Script

```bash
python optimize_production_sequence.py <input_file> [output_file]
```

**Examples:**
```bash
# Optimize from Excel file and save to Excel
python optimize_production_sequence.py vehicle_data.xlsx output.xlsx

# Optimize from CSV file and save to CSV
python optimize_production_sequence.py vehicle_data.csv output.csv

# Optimize and print results only (no output file)
python optimize_production_sequence.py vehicle_data.csv
```

### Input File Format

The input file (Excel or CSV) must contain at least these columns:
- `vin` - Vehicle Identification Number (unique identifier)
- `paint` - Paint code

Optional columns:
- `production_sequence` - Original production sequence
- `planned_ga_in_datetime` - Original planned datetime
- Other vehicle attributes (country, stage, wheels, etc.)

### Output

The script generates:
1. **Console output** with:
   - Number of unique paint options
   - Optimization metrics (changeovers, batches, etc.)
   - Paint distribution per 100 units
   - First 20 vehicles in optimized sequence

2. **Output file** (if specified) with:
   - `vin` - Vehicle Identification Number
   - `paint` - Paint code
   - `production_sequence` - Optimized production sequence (1 to N)
   - `planned_ga_in_datetime` - Updated production datetime
   - All other original columns

## SQL Scripts

The SQL file provides:

1. **Data Loading**: Staging table creation and CSV import
2. **Analysis Queries**: Paint distribution, batch calculations
3. **Reporting**: Changeover analysis, level-loading metrics
4. **Validation**: Duplicate checks, gap analysis

### Using SQL Scripts

```sql
-- Load data from CSV
COPY vehicle_staging FROM '/path/to/vehicle_data.csv' WITH (FORMAT csv, HEADER true);

-- Run analysis queries
SELECT * FROM vehicle_staging;

-- After running Python optimization and loading results:
SELECT vin, paint, production_sequence FROM vehicle_optimized;
```

## Algorithm Overview

The solution uses **Mixed Integer Programming (MILP)** with Google OR-Tools:

1. **Decision Variables**:
   - `x[c,b]` = 1 if batch `b` is assigned to paint color `c`, else 0
   - `y[b]` = 1 if batch `b` differs from batch `b-1` (changeover)

2. **Constraints**:
   - Each batch assigned exactly one paint color
   - Total batches per paint equals required batches (based on vehicle count)
   - Changeover indicators linked to paint differences between consecutive batches

3. **Objective Function**:
   - Primary: Minimize total changeovers (weight = 1000)
   - Secondary: Minimize deviation from ideal level-loaded positions (weight = 1)

4. **Level-Loading**:
   - Distributes batches of each paint color evenly across production window
   - Calculates ideal positions based on batch counts
   - Penalizes deviations from ideal positions

## Output Format

### Question 1: How many unique paint options are available?
**Answer**: A single number (e.g., 8)

### Question 2: What is the optimal VIN sequence from Paint Shop's perspective?
**Answer**: Excel/CSV list with columns:
- VIN
- Paint
- Production Sequence

## Example

```bash
$ python optimize_production_sequence.py vehicle_data.csv output.csv

================================================================================
Production Sequence Optimizer for Paint Shop
================================================================================

1. Loading vehicle data...
   Loaded 500 vehicles

2. Analyzing paint distribution...
   Found 8 unique paint options:
     PBSB: 45 vehicles, 3 batches
     PMBL: 30 vehicles, 2 batches
     ...

3. Solving batch assignment optimization...
   Solving MILP with 35 batches and 8 paint colors...
   Solution found! Number of changeovers: 12

4. Assigning vehicles to batches...
5. Updating production datetimes...
6. Calculating metrics...

================================================================================
OPTIMIZATION RESULTS
================================================================================

Question 1: How many unique paint options are available?
Answer: 8

Optimization Metrics:
  Total vehicles: 500
  Total batches: 35
  Paint changeovers: 12

Paint Distribution (per 100 units):
  PBSB: 9.00% (45 vehicles)
  PMBL: 6.00% (30 vehicles)
  ...
```

## Notes

- **Batch Size**: Fixed at 20 vehicles per batch
- **Changeovers**: Counted when consecutive batches have different paint colors
- **Level-Loading**: Batches of each paint are distributed evenly across the sequence
- **Deterministic Ordering**: Within each batch, vehicles maintain their original production sequence order
- **Scalability**: Handles up to ~10,000 vehicles efficiently

## Troubleshooting

**Error: "Could not create SCIP solver"**
- Install SCIP solver: `pip install ortools` (includes SCIP)
- Or use alternative solver by changing `'SCIP'` to `'CBC'` in the code

**Error: "No solution found"**
- Check data format (required columns present)
- Verify paint distribution allows valid solution
- Try increasing solver time limit

**Memory issues with large datasets**
- Consider pre-grouping by paint before optimization
- Use database staging for very large datasets

## License

This solution is provided as-is for the demand planning use case.
