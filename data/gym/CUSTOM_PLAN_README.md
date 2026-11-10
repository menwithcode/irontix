# Custom Workout Plan Import Guide

This guide explains how to create, format, and import your own custom training plan into the gym app.

## How It Works
1. Open or download `custom_plan_template.csv`.
2. Fill in your training days and exercises following the rules below.
3. Import the completed CSV file into the app.

## Column Specification
The CSV file must contain the following header in exact order:
`day_number,weekday,day_label,order,exercise_key,start_weight_kg`

- **day_number**: Integer from 1 to 7 representing the day of the week (1 = Monday, 2 = Tuesday, ..., 7 = Sunday).
- **weekday**: Three-letter abbreviation matching day_number: Mon, Tue, Wed, Thu, Fri, Sat, Sun.
- **day_label**: Descriptive label for the session (e.g., Push, Pull, Legs, Upper, Lower, Full Body).
- **order**: Exercise order sequence within that specific day (1, 2, 3, ...).
- **exercise_key**: Must EXACTLY match a valid slug from `exercise_keys_for_ai.csv` (e.g. `barbell_bench_press`).
- **start_weight_kg**: Optional starting working weight in kilograms. If provided, it must be a positive multiple of 2.5 (e.g., 20, 22.5, 45). Leave blank for bodyweight or auto-progression.

## Rules and Constraints
- **Rest Days**: Any day not listed in the file is automatically designated as a rest day.
- **Limits**: Maximum 7 training days per week, and a maximum of 12 exercises per training day.
- **Valid Keys Only**: Never invent exercise names or keys. Every exercise must exist in `exercise_keys_for_ai.csv` (contains all 1,275 video movements; keys marked `is_curated = TRUE` represent the 182 high-yield commercial gym staples).
- **Level Appropriateness**: You can include exercises from your onboarding level and any level below it.

## Common Mistakes to Avoid
- Misspelled exercise keys: Always copy keys from `exercise_keys_for_ai.csv`.
- Non-standard weight increments: Weights must be multiples of 2.5 kg (e.g. use 12.5, not 12 or 13).
- Missing days or wrong order numbers: Number order sequentially starting at 1 for each day.
- Extra text, quotes, or markdown formatting: The file must be clean standard CSV.
