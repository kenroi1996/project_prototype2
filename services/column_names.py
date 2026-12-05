"""
Column names
============
Maps the column names the offices use (any case) to the merged dataset's
standard names, e.g. id_no / student_id -> Student_ID.
"""
import pandas as pd


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    column_map = {
        "student_id":               "Student_ID",
        "id_no":                    "Student_ID",
        "program":                  "Program",
        "college":                  "College",
        "seccode":                  "SecCode",
        "year":                     "Year",
        "sex_code":                 "Sex_code",
        "home_address":             "Home_Address",
        "civil_status":             "Civil_Status",
        "entrance_exam_score":      "Entrance_Exam_Score",
        "family_income":            "Family_Income",
        "family_income_bracket":    "Family_Income",
        "parent_highest_education": "Parent_Highest_Education",
        "hs_gpa":                   "HS_GPA",
        "year_graduated":           "Year_Graduated",
        "shs_strand":               "SHS_Strand",
        "hs_type":                  "HS_Type",
        "graduation_honors":        "Graduation_Honors",
        "hs_school":                "HS_School",
        "hs_schoolname":            "HS_School",
        "year_enrolled":            "Year_Enrolled",
        "scholarship_applicant":    "Scholarship_Applicant",
        "scholarship_type":         "Scholarship_Type",
        "birthdate":                "Birthdate",
        "final_avg_grd":            "Final_Avg_GRD",
        "religion":                 "Religion",
        "municipality":             "Municipality",
        "first_yr_1st_sem":         "First_Yr_1st_Sem",
        "tes_award_no":             "TES_Award_No",
        "internet_access":          "Internet_Access",
        "dedicated_device":         "Dedicated_Device",
        "household_income_level":   "Family_Income",
        "device_availability":      "Device_Availability",
        "residence_type":           "Residence_Type",
        "personal_concern":         "Personal_Concern",
    }
    # Case-insensitive match so HOME_ADDRESS, home_address, Home_Address
    # all map to the canonical "Home_Address" form.
    actual_lower = {col.lower(): col for col in df.columns}
    rename_dict = {
        actual_lower[key]: canonical
        for key, canonical in column_map.items()
        if key in actual_lower and actual_lower[key] != canonical
    }
    if rename_dict:
        df = df.rename(columns=rename_dict)
    return df


