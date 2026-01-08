"""
Production Sequence Optimizer for Paint Shop
Optimizes vehicle production sequence to minimize paint changeovers and level-load paint usage.
Uses Mixed Integer Programming (MILP) approach with Google OR-Tools.
"""

import pandas as pd
import numpy as np
from ortools.linear_solver import pywraplp
from datetime import datetime, timedelta
import sys
from typing import Dict, List, Tuple
import math


def load_vehicle_data(file_path: str) -> pd.DataFrame:
    """
    Load vehicle data from Excel, CSV, or other supported formats.
    
    Args:
        file_path: Path to the data file
        
    Returns:
        DataFrame with vehicle data
    """
    if file_path.endswith('.xlsx') or file_path.endswith('.xls'):
        df = pd.read_excel(file_path)
    elif file_path.endswith('.csv'):
        df = pd.read_csv(file_path)
    else:
        raise ValueError(f"Unsupported file format: {file_path}")
    
    # Ensure required columns exist
    required_cols = ['vin', 'paint']
    missing_cols = [col for col in required_cols if col not in df.columns]
    if missing_cols:
        raise ValueError(f"Missing required columns: {missing_cols}")
    
    return df


def analyze_paint_distribution(df: pd.DataFrame) -> Dict:
    """
    Analyze paint distribution in the vehicle dataset.
    
    Args:
        df: DataFrame with vehicle data
        
    Returns:
        Dictionary with paint analysis results
    """
    paint_counts = df['paint'].value_counts().to_dict()
    unique_paints = sorted(df['paint'].unique())
    
    # Calculate batches needed per paint
    BATCH_SIZE = 20
    paint_batch_info = {}
    total_batches = 0
    
    for paint in unique_paints:
        count = paint_counts[paint]
        full_batches = count // BATCH_SIZE
        remainder = count % BATCH_SIZE
        total_batches += full_batches
        if remainder > 0:
            total_batches += 1  # Partial batch needed
        
        paint_batch_info[paint] = {
            'count': count,
            'full_batches': full_batches,
            'remainder': remainder,
            'total_batches': full_batches + (1 if remainder > 0 else 0)
        }
    
    return {
        'unique_paints': unique_paints,
        'num_unique_paints': len(unique_paints),
        'paint_counts': paint_counts,
        'paint_batch_info': paint_batch_info,
        'total_vehicles': len(df),
        'total_batches_needed': total_batches
    }


def solve_batch_assignment_milp(paint_analysis: Dict) -> Tuple[List[int], Dict]:
    """
    Solve the batch assignment problem using Mixed Integer Programming.
    
    Objective: Minimize paint changeovers while level-loading batches.
    
    Args:
        paint_analysis: Dictionary with paint distribution analysis
        
    Returns:
        Tuple of (batch_assignments, solver_info)
        batch_assignments: List where batch_assignments[b] = paint_index for batch b
    """
    unique_paints = paint_analysis['unique_paints']
    num_paints = paint_analysis['num_unique_paints']
    paint_batch_info = paint_analysis['paint_batch_info']
    total_batches = paint_analysis['total_batches_needed']
    
    # Create solver
    solver = pywraplp.Solver.CreateSolver('SCIP')
    if not solver:
        raise RuntimeError("Could not create SCIP solver")
    
    # Decision variables:
    # x[c][b] = 1 if batch b is assigned to paint color c, else 0
    x = {}
    for c in range(num_paints):
        for b in range(total_batches):
            x[(c, b)] = solver.IntVar(0, 1, f'x_paint{c}_batch{b}')
    
    # Changeover variables:
    # y[b] = 1 if batch b is different from batch b-1 (changeover), else 0
    y = {}
    for b in range(total_batches):
        y[b] = solver.IntVar(0, 1, f'y_changeover_batch{b}')
    
    # Constraints:
    # 1. Each batch is assigned exactly one paint color
    for b in range(total_batches):
        solver.Add(sum(x[(c, b)] for c in range(num_paints)) == 1)
    
    # 2. Total batches assigned to each paint equals required batches
    for c, paint in enumerate(unique_paints):
        required_batches = paint_batch_info[paint]['total_batches']
        solver.Add(sum(x[(c, b)] for b in range(total_batches)) == required_batches)
    
    # 3. Link changeover variables: y[b] >= x[c,b] - x[c,b-1] for all c, b > 0
    # This ensures y[b] = 1 when batch b has different paint than batch b-1
    for b in range(1, total_batches):
        for c in range(num_paints):
            # y[b] >= x[c,b] - x[c,b-1] for each color c
            # This means: if x[c,b] = 1 and x[c,b-1] = 0, then y[b] >= 1
            solver.Add(y[b] >= x[(c, b)] - x[(c, b-1)])
    
    # 4. Additional constraint: y[b] should be 1 if any color changes
    # Since each batch has exactly one color, we can use a simpler formulation
    # y[b] = 0 if batch b has the same color as batch b-1, else 1
    for b in range(1, total_batches):
        # Create auxiliary variables: same_color[c] = 1 if both batches b and b-1 have color c
        same_color = {}
        for c in range(num_paints):
            same_color[c] = solver.IntVar(0, 1, f'same_color_c{c}_b{b}')
            # same_color[c] = x[c,b] AND x[c,b-1]
            solver.Add(same_color[c] <= x[(c, b)])
            solver.Add(same_color[c] <= x[(c, b-1)])
            solver.Add(same_color[c] >= x[(c, b)] + x[(c, b-1)] - 1)
        
        # If any same_color[c] = 1, then y[b] = 0 (no changeover)
        # If all same_color[c] = 0, then y[b] = 1 (changeover)
        # y[b] = 1 - max(same_color)
        # Since exactly one x[c,b] = 1 and one x[c,b-1] = 1, exactly one same_color[c] can be 1
        # So: sum(same_color) = 0 or 1, and y[b] = 1 - sum(same_color)
        solver.Add(y[b] == 1 - sum(same_color[c] for c in range(num_paints)))
    
    # Objective: Minimize total changeovers with level-loading penalty
    # Primary objective: minimize changeovers (y[b] variables)
    # Secondary: penalize deviation from ideal level-loaded positions
    
    # Calculate ideal positions for level-loading
    ideal_positions = {}
    for c, paint in enumerate(unique_paints):
        num_batches = paint_batch_info[paint]['total_batches']
        if num_batches > 0:
            ideal_positions[c] = []
            # Distribute batches evenly across production window
            for i in range(num_batches):
                # Ideal position for i-th batch of color c
                ideal_pos = int((i + 0.5) * total_batches / num_batches)
                ideal_positions[c].append(ideal_pos)
    
    # Build objective function
    objective_terms = []
    
    # Primary: Minimize changeovers (weight = 1000 to prioritize)
    for b in range(total_batches):
        objective_terms.append(1000 * y[b])
    
    # Secondary: Penalize deviation from ideal positions (weight = 1)
    # For each paint color c, calculate penalty based on actual batch positions vs ideal
    # Since each paint c has num_batches batches, we need to track which batch is which
    # Simplified approach: penalize batches that are far from their ideal positions
    for c, paint in enumerate(unique_paints):
        if c in ideal_positions and len(ideal_positions[c]) > 0:
            num_batches_c = paint_batch_info[paint]['total_batches']
            # For each batch position b, if x[c,b] = 1, calculate min distance to any ideal position
            for b in range(total_batches):
                # Calculate minimum deviation from all ideal positions for this paint
                min_deviation = min(abs(b - ideal_pos) for ideal_pos in ideal_positions[c])
                # Add penalty: x[c,b] * min_deviation
                objective_terms.append(x[(c, b)] * min_deviation)
    
    solver.Minimize(sum(objective_terms))
    
    # Solve
    print(f"Solving MILP with {total_batches} batches and {num_paints} paint colors...")
    status = solver.Solve()
    
    if status == pywraplp.Solver.OPTIMAL or status == pywraplp.Solver.FEASIBLE:
        # Extract batch assignments
        batch_assignments = []
        for b in range(total_batches):
            for c in range(num_paints):
                if x[(c, b)].solution_value() > 0.5:
                    batch_assignments.append(c)
                    break
        
        # Count changeovers
        num_changeovers = sum(1 for b in range(1, total_batches) if y[b].solution_value() > 0.5)
        
        solver_info = {
            'status': 'OPTIMAL' if status == pywraplp.Solver.OPTIMAL else 'FEASIBLE',
            'num_changeovers': num_changeovers,
            'objective_value': solver.Objective().Value(),
            'total_batches': total_batches
        }
        
        print(f"Solution found! Number of changeovers: {num_changeovers}")
        return batch_assignments, solver_info
    else:
        raise RuntimeError(f"No solution found. Status: {status}")


def assign_vehicles_to_batches(df: pd.DataFrame, batch_assignments: List[int], 
                                paint_analysis: Dict) -> pd.DataFrame:
    """
    Assign individual vehicles to batches based on batch paint assignments.
    
    Args:
        df: Original vehicle DataFrame
        batch_assignments: List of paint indices for each batch
        paint_analysis: Dictionary with paint analysis
        
    Returns:
        DataFrame with batch_id and optimized production_sequence
    """
    unique_paints = paint_analysis['unique_paints']
    BATCH_SIZE = 20
    
    # Group vehicles by paint
    vehicles_by_paint = {}
    for paint in unique_paints:
        paint_df = df[df['paint'] == paint].copy()
        # Sort by original production_sequence for deterministic ordering
        if 'production_sequence' in paint_df.columns:
            paint_df = paint_df.sort_values('production_sequence')
        else:
            paint_df = paint_df.sort_index()
        vehicles_by_paint[paint] = paint_df.reset_index(drop=True)
    
    # Assign vehicles to batches
    paint_vehicle_index = {paint: 0 for paint in unique_paints}
    result_rows = []
    batch_id = 1
    
    for batch_idx, paint_idx in enumerate(batch_assignments):
        paint = unique_paints[paint_idx]
        
        # Get the next batch of vehicles for this paint
        start_idx = paint_vehicle_index[paint]
        remaining_vehicles = len(vehicles_by_paint[paint]) - start_idx
        vehicles_to_assign = min(BATCH_SIZE, remaining_vehicles)
        
        if vehicles_to_assign > 0:
            end_idx = start_idx + vehicles_to_assign
            batch_vehicles = vehicles_by_paint[paint].iloc[start_idx:end_idx].copy()
            batch_vehicles['batch_id'] = batch_id
            result_rows.append(batch_vehicles)
            paint_vehicle_index[paint] = end_idx
            batch_id += 1
    
    # Combine all batches
    if not result_rows:
        raise ValueError("No vehicles assigned to batches!")
    
    df_result = pd.concat(result_rows, ignore_index=True)
    
    # Sort by batch_id, then by original production_sequence within batch
    sort_cols = ['batch_id']
    if 'production_sequence' in df_result.columns:
        sort_cols.append('production_sequence')
    df_result = df_result.sort_values(sort_cols)
    
    # Assign new production_sequence (1 to N)
    df_result['production_sequence_new'] = range(1, len(df_result) + 1)
    
    return df_result


def update_production_datetimes(df: pd.DataFrame, start_datetime: str = None) -> pd.DataFrame:
    """
    Update planned_ga_in_datetime based on new production sequence.
    
    Args:
        df: DataFrame with production_sequence_new
        start_datetime: Starting datetime string (default: first datetime in original data)
        
    Returns:
        DataFrame with updated planned_ga_in_datetime
    """
    df = df.copy()
    
    if start_datetime:
        start_dt = pd.to_datetime(start_datetime)
    else:
        # Use the earliest datetime from original data, or default
        if 'planned_ga_in_datetime' in df.columns and pd.notna(df['planned_ga_in_datetime']).any():
            start_dt = pd.to_datetime(df['planned_ga_in_datetime'], errors='coerce').min()
            if pd.isna(start_dt):
                start_dt = pd.to_datetime('9/15/2025 08:00 am')
        else:
            start_dt = pd.to_datetime('9/15/2025 08:00 am')
    
    # Sort by new production sequence
    df = df.sort_values('production_sequence_new')
    
    # Assign sequential times (1 minute apart)
    time_deltas = [timedelta(minutes=i) for i in range(len(df))]
    df['planned_ga_in_datetime_new'] = start_dt + pd.Series(time_deltas)
    
    return df


def calculate_metrics(df_optimized: pd.DataFrame, paint_analysis: Dict, 
                     solver_info: Dict) -> Dict:
    """
    Calculate summary metrics for the optimized sequence.
    
    Args:
        df_optimized: Optimized DataFrame with batch assignments
        paint_analysis: Paint distribution analysis
        solver_info: Solver information including changeovers
        
    Returns:
        Dictionary with metrics
    """
    total_vehicles = len(df_optimized)
    
    # Paint distribution per 100 units
    paint_distribution = {}
    for paint in paint_analysis['unique_paints']:
        count = len(df_optimized[df_optimized['paint'] == paint])
        percentage = (count / total_vehicles) * 100
        paint_distribution[paint] = {
            'count': count,
            'percentage': percentage,
            'per_100_units': round(percentage, 2)
        }
    
    # Calculate actual changeovers from sequence
    actual_changeovers = 0
    prev_paint = None
    for _, row in df_optimized.sort_values('production_sequence_new').iterrows():
        if prev_paint is not None and row['paint'] != prev_paint:
            actual_changeovers += 1
        prev_paint = row['paint']
    
    return {
        'total_vehicles': total_vehicles,
        'num_unique_paints': paint_analysis['num_unique_paints'],
        'num_changeovers': actual_changeovers,
        'num_batches': solver_info['total_batches'],
        'paint_distribution': paint_distribution
    }


def optimize_production_sequence(input_file: str, output_file: str = None) -> pd.DataFrame:
    """
    Main function to optimize production sequence.
    
    Args:
        input_file: Path to input Excel/CSV file
        output_file: Optional path to save output Excel file
        
    Returns:
        Optimized DataFrame with production sequence
    """
    print("=" * 80)
    print("Production Sequence Optimizer for Paint Shop")
    print("=" * 80)
    
    # Step 1: Load data
    print("\n1. Loading vehicle data...")
    df = load_vehicle_data(input_file)
    print(f"   Loaded {len(df)} vehicles")
    
    # Step 2: Analyze paint distribution
    print("\n2. Analyzing paint distribution...")
    paint_analysis = analyze_paint_distribution(df)
    print(f"   Found {paint_analysis['num_unique_paints']} unique paint options:")
    for paint, info in paint_analysis['paint_batch_info'].items():
        print(f"     {paint}: {info['count']} vehicles, {info['total_batches']} batches")
    
    # Step 3: Solve batch assignment problem
    print("\n3. Solving batch assignment optimization...")
    batch_assignments, solver_info = solve_batch_assignment_milp(paint_analysis)
    
    # Step 4: Assign vehicles to batches
    print("\n4. Assigning vehicles to batches...")
    df_optimized = assign_vehicles_to_batches(df, batch_assignments, paint_analysis)
    
    # Step 5: Update production datetimes
    print("\n5. Updating production datetimes...")
    df_optimized = update_production_datetimes(df_optimized)
    
    # Step 6: Calculate metrics
    print("\n6. Calculating metrics...")
    metrics = calculate_metrics(df_optimized, paint_analysis, solver_info)
    
    # Step 7: Prepare output
    df_output = df_optimized.copy()
    df_output['production_sequence'] = df_output['production_sequence_new']
    df_output['planned_ga_in_datetime'] = df_output['planned_ga_in_datetime_new']
    
    # Keep all original columns plus optimized ones
    output_columns = ['vin', 'paint', 'production_sequence', 'planned_ga_in_datetime']
    # Add all other original columns
    for col in df.columns:
        if col not in output_columns:
            output_columns.append(col)
    
    # Select only columns that exist
    df_output = df_output[[col for col in output_columns if col in df_output.columns]]
    
    # Step 8: Print results
    print("\n" + "=" * 80)
    print("OPTIMIZATION RESULTS")
    print("=" * 80)
    print(f"\nQuestion 1: How many unique paint options are available?")
    print(f"Answer: {metrics['num_unique_paints']}")
    
    print(f"\nOptimization Metrics:")
    print(f"  Total vehicles: {metrics['total_vehicles']}")
    print(f"  Total batches: {metrics['num_batches']}")
    print(f"  Paint changeovers: {metrics['num_changeovers']}")
    
    print(f"\nPaint Distribution (per 100 units):")
    for paint, dist in sorted(metrics['paint_distribution'].items()):
        print(f"  {paint}: {dist['per_100_units']:.2f}% ({dist['count']} vehicles)")
    
    # Step 9: Save output if specified
    if output_file:
        print(f"\nSaving results to {output_file}...")
        if output_file.endswith('.xlsx'):
            df_output.to_excel(output_file, index=False)
        elif output_file.endswith('.csv'):
            df_output.to_csv(output_file, index=False)
        print("   Done!")
    
    print("\n" + "=" * 80)
    
    return df_output


if __name__ == "__main__":
    # Example usage
    if len(sys.argv) < 2:
        print("Usage: python optimize_production_sequence.py <input_file> [output_file]")
        print("\nExample:")
        print("  python optimize_production_sequence.py vehicle_data.xlsx output.xlsx")
        print("  python optimize_production_sequence.py vehicle_data.csv output.csv")
        sys.exit(1)
    
    input_file = sys.argv[1]
    output_file = sys.argv[2] if len(sys.argv) > 2 else None
    
    try:
        df_result = optimize_production_sequence(input_file, output_file)
        
        # Print first 20 rows of optimized sequence
        print("\nFirst 20 vehicles in optimized sequence:")
        output_cols = ['vin', 'paint', 'production_sequence']
        print(df_result[output_cols].head(20).to_string(index=False))
        
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
