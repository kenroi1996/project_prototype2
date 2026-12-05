"""
Shared SQL pieces for reading prediction results (new ERD).

Queries use these aliases:
  fsr  fact_prediction_result
  dp   dim_program        dd  dim_department     dc  dim_college
  sec  dim_section        ds  dim_student        rl  dim_risk_level
  t    dim_academic_term
  sg / sr  the student's Guidance / Registrar upload for the same term
"""

FACT = "public.fact_prediction_result"

# Program -> department -> college (the ERD reaches college through
# department).
PROGRAM_JOINS = """
    LEFT JOIN public.dim_program    dp ON dp.program_key    = fsr.program_key
    LEFT JOIN public.dim_department dd ON dd.department_key = dp.department_key
    LEFT JOIN public.dim_college    dc ON dc.college_key    = dd.college_key
"""

PROGRAM_NAME = "COALESCE(dp.program_name, dp.program_code)"
COLLEGE_NAME = "COALESCE(dc.college_name, dc.college_code)"

SECTION_JOIN = """
    LEFT JOIN public.dim_section sec ON sec.section_key = fsr.section_key
"""

# Entrance exam score and high-school GPA are no longer on the fact table;
# they come from the Guidance and Registrar uploads for the same term.
# Requires ds (dim_student) to be joined.
STAGING_JOINS = """
    LEFT JOIN public.stg_office_upload sg
           ON sg.office = 'guidance'  AND sg.term_key = fsr.term_key
          AND sg.student_id = ds.student_id
    LEFT JOIN public.stg_office_upload sr
           ON sr.office = 'registrar' AND sr.term_key = fsr.term_key
          AND sr.student_id = ds.student_id
"""

ENTRANCE_EXAM = "(sg.row_data->>'entrance_exam_score')::numeric"
HS_GPA        = "(sr.row_data->>'hs_gpa')::numeric"
