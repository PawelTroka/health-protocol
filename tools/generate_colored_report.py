import re
from html import escape
import math
import os
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.health_sync.monthly import CATEGORICAL_METRICS, METRICS, apply_report_overlay, load_monthly
from tools.health_sync.report_layout import layout, counts
from tools.health_sync.report_colors import PAGE_BACKGROUND, ALTERNATE_ROW_BACKGROUND, readable_text_color
from tools.health_sync.ecg_records import render_ecg_html, render_ecg_md
from tools.health_sync.lab_layout import ANA_ENA_MARKERS, POLYCHECK_MARKERS, lab_groups
from tools.health_sync.result_bounds import bound_within_reference, bounded_comparison, is_bounded
from tools.health_sync.number_display import compact_measurement, compact_reference
from tools.health_sync.result_numbers import parse_reference, parse_result
from tools.health_sync.report_guidance import (
    NEUTRAL, guide_reference, guide_status, numerical_change, vitals_trend,
    STOOL_RESIDUE_MARKERS, stool_residue_rank,
)
from tools.health_sync.microbiota_guidance import microbiota_reference, microbiota_status
from tools.health_sync.vitals_targets import rule_for as vital_rule, classification_parts
from tools.imaging_report import (
    GROUPS as IMAGING_GROUPS, IMAGING_CSS, imaging_group_anchor, markdown_heading_anchor,
    render_imaging_html, render_imaging_md, validate_imaging_sources,
)
from tools.historical_labs import HISTORICAL_LABS, HISTORICAL_LABS_SOURCE


MICROBIOTA_CATEGORY = "Gut Microbiota (GA-map)"

REPORT_ROOT = Path(__file__).resolve().parents[1]
synced_monthly = load_monthly(os.environ.get("HEALTH_PROTOCOL_VITALS_MONTHLY", REPORT_ROOT / "results" / "vitals_monthly.json"))

def lerp(a, b, t):
    return int(a + (b - a) * t)

def get_color_hex(score):
    # Palette Definition
    # 0.0 - 1.0: INSIDE RANGE (Blue -> Green)
    # 1.0 - 2.0: JUST OUTSIDE (Yellow)
    # 2.0 - 3.0: SIGNIFICANTLY OUTSIDE (Orange)
    # > 3.0: CRITICAL (Red)

    stops = [
        (0.00, (0, 0, 139), "🔵"),      # Dark Blue (Optimal)
        (0.40, (0, 191, 255), "🔵"),    # Light Blue (Good)
        (0.70, (0, 128, 0), "🟢"),      # Dark Green (Normal)
        (1.00, (50, 205, 50), "🟢"),    # Light Green (Limit of Normal)
        (1.20, (255, 215, 0), "🟡"),    # Yellow (Just Outside)
        (2.00, (255, 165, 0), "🟠"),    # Orange (Significant Deviation)
        (3.00, (255, 69, 0), "🟠"),     # Dark Orange (High Deviation)
        (3.50, (220, 53, 69), "🔴"),    # Red (Critical)
        (4.50, (139, 0, 0), "🔴")       # Dark Red
    ]

    if score < 0: score = 0
    
    # Find the two stops we are between
    lower = stops[0]
    upper = stops[-1]
    
    for s in stops:
        if s[0] <= score:
            lower = s
        if s[0] >= score:
            upper = s
            break
            
    # Interpolate Color
    if lower == upper:
        r, g, b = lower[1]
    else:
        t = (score - lower[0]) / (upper[0] - lower[0])
        c1 = lower[1]
        c2 = upper[1]
        r = lerp(c1[0], c2[0], t)
        g = lerp(c1[1], c2[1], t)
        b = lerp(c1[2], c2[2], t)

    hex_color = f"#{r:02x}{g:02x}{b:02x}"
    
    # Determine Emoji strictly by zone
    if score <= 0.6:
        emoji = "🔵" # Optimal/Good
    elif score <= 1.00001:
        emoji = "🟢" # Normal
    elif score <= 2.0:
        emoji = "🟡" # Caution (Widened)
    elif score <= 3.0:
        emoji = "🟠" # Warning (Shifted)
    else:
        emoji = "🔴" # Critical (Shifted)
    
    return hex_color, emoji

def get_direction(val_str, ref_range):
    if is_bounded(val_str):
        return None  # A reporting limit does not locate the actual measurement.
    parsed = parse_result(val_str)
    reference = parse_reference(ref_range)
    if parsed is None or parsed.operator or reference is None:
        return None
    val = parsed.value
    if isinstance(reference, tuple):
        low, high = reference
        if val < low: return "↓"
        if val > high: return "↑"
        return ""
    # Preserve the existing score-boundary convention for exact readings.
    if reference.operator in {"<", "<="} and val > reference.value:
        return "↑"
    if reference.operator in {">", ">="} and val < reference.value:
        return "↓"
    return ""

def low_good_target(reference, optimal_max, high_limit, low_limit=None):
    target = {
        "reference": reference,
        "type": "low_good",
        "optimal_max": optimal_max,
        "high_limit": high_limit,
    }
    if low_limit is not None:
        target["low_limit"] = low_limit
    return target

def high_good_target(reference, low_limit, optimal_min, high_limit=None):
    target = {
        "reference": reference,
        "type": "high_good",
        "low_limit": low_limit,
        "optimal_min": optimal_min,
    }
    if high_limit is not None:
        target["high_limit"] = high_limit
    return target

def optimal_range_target(reference, low_limit, optimal_min, optimal_max, high_limit):
    return {
        "reference": reference,
        "type": "optimal_range",
        "low_limit": low_limit,
        "optimal_min": optimal_min,
        "optimal_max": optimal_max,
        "high_limit": high_limit,
    }

def high_good_range_target(reference, low_limit, optimal_min, optimal_max, high_limit):
    return {
        "reference": reference,
        "type": "high_good_range",
        "low": low_limit,
        "optimal_min": optimal_min,
        "optimal_max": optimal_max,
        "high_limit": high_limit,
    }

def blood_pressure_target(reference, systolic, diastolic):
    return {
        "reference": reference,
        "type": "blood_pressure",
        "systolic": systolic,
        "diastolic": diastolic,
    }

target_overrides = {
    # Morphology
    ("Morphology", "Hemoglobin"): optimal_range_target("13.0 - 18.0; target 14.0 - 16.2", 13.0, 14.0, 16.2, 18.0),
    ("Morphology", "Hematocrit"): optimal_range_target("40 - 52; target 42 - 48", 40.0, 42.0, 48.0, 52.0),
    ("Morphology", "Erythrocytes"): optimal_range_target("4.5 - 6.5; target 4.8 - 5.6", 4.5, 4.8, 5.6, 6.5),
    ("Morphology", "MCV"): optimal_range_target("80 - 98; target 84 - 92", 80.0, 84.0, 92.0, 98.0),
    ("Morphology", "MCH"): optimal_range_target("27 - 32; target 29 - 31", 27.0, 29.0, 31.0, 32.0),
    ("Morphology", "MCHC"): optimal_range_target("31 - 37; target 33 - 35", 31.0, 33.0, 35.0, 37.0),
    ("Morphology", "RDW-CV"): low_good_target("11.5 - 14.5; target <= 13.2", 13.2, 14.5, 10.5),
    ("Morphology", "RDW-SD"): optimal_range_target("35.1 - 43.9; target 36 - 42", 35.1, 36.0, 42.0, 43.9),
    ("Morphology", "Leukocytes"): optimal_range_target("4.0 - 11.0; target 4.5 - 8.0", 4.0, 4.5, 8.0, 11.0),
    ("Morphology", "Neutrophils"): optimal_range_target("1.9 - 7; target 2.0 - 5.0", 1.9, 2.0, 5.0, 7.0),
    ("Morphology", "Neutrophils %"): optimal_range_target("45 - 70; target 45 - 60", 40.0, 45.0, 60.0, 70.0),
    ("Morphology", "Lymphocytes"): optimal_range_target("1.5 - 4.5; target 1.5 - 3.5", 1.5, 1.5, 3.5, 4.5),
    ("Morphology", "Lymphocytes %"): optimal_range_target("25 - 45; target 25 - 40", 25.0, 25.0, 40.0, 45.0),
    ("Morphology", "Monocytes"): optimal_range_target("0.1 - 0.9; target 0.2 - 0.8", 0.1, 0.2, 0.8, 0.9),
    ("Morphology", "Monocytes %"): optimal_range_target("2 - 9; target 2 - 8", 2.0, 2.0, 8.0, 9.0),
    ("Morphology", "Eosinophils"): low_good_target("< 0.5; target <= 0.3", 0.3, 0.5),
    ("Morphology", "Eosinophils %"): low_good_target("0.00 - 5.00; target <= 3.0", 3.0, 5.0),
    ("Morphology", "Basophils"): low_good_target("0.00 - 0.10; target <= 0.08", 0.08, 0.10),
    ("Morphology", "Basophils %"): low_good_target("0.00 - 1.00; target <= 0.8", 0.8, 1.0),
    ("Morphology", "Immature Granulocytes"): low_good_target("< 0.04; target 0", 0.0, 0.04),
    ("Morphology", "Immature Granulocytes %"): low_good_target("0.0 - 0.5; target <= 0.3", 0.3, 0.5),
    ("Morphology", "Platelets"): optimal_range_target("150 - 400; target 180 - 300", 150.0, 180.0, 300.0, 400.0),
    ("Morphology", "PCT"): optimal_range_target("0.12 - 0.36; target 0.18 - 0.32", 0.12, 0.18, 0.32, 0.36),
    ("Morphology", "PDW"): optimal_range_target("9.8 - 16.1; target 10 - 14", 9.8, 10.0, 14.0, 16.1),
    ("Morphology", "MPV"): optimal_range_target("7 - 12; target 8 - 11", 7.0, 8.0, 11.0, 12.0),
    ("Morphology", "P-LCR"): optimal_range_target("19.2 - 47; target 20 - 40", 19.2, 20.0, 40.0, 47.0),

    # Remaining legacy vitals; sourced wearable/body targets live in vitals_targets.py.
    ("Vitals & Functional Health", "Blood Pressure"): blood_pressure_target(
        "<120/<80 (goal 100–115/60–75)",
        {"low_limit": 90.0, "optimal_min": 100.0, "optimal_max": 115.0, "high_limit": 120.0},
        {"low_limit": 55.0, "optimal_min": 60.0, "optimal_max": 75.0, "high_limit": 80.0},
    ),
    ("Vitals & Functional Health", "Nighttime BP Dip"): optimal_range_target("10–20", 0.0, 10.0, 20.0, 25.0),
    ("Vitals & Functional Health", "Temperature"): optimal_range_target("36.1–37.2 (goal 36.5–37.0)", 36.1, 36.5, 37.0, 37.2),

    # Metabolic, liver, kidney
    ("Metabolic Health", "Glucose"): optimal_range_target("70 - 99; target 70 - 85", 70.0, 70.0, 85.0, 99.0),
    ("Metabolic Health", "HbA1c"): optimal_range_target("4.8 - 5.9; target 4.8 - 5.3", 4.8, 4.8, 5.3, 5.9),
    ("Metabolic Health", "Insulin"): low_good_target("2.6 - 24.9; target 2.6 - 8", 8.0, 24.9, 2.6),
    ("Metabolic Health", "ALT"): low_good_target("< 41; target <= 20", 20.0, 41.0),
    ("Metabolic Health", "AST"): optimal_range_target("< 40; target 15 - 30", 10.0, 15.0, 30.0, 40.0),
    ("Metabolic Health", "GGTP"): low_good_target("< 60; target <= 20", 20.0, 60.0),
    ("Metabolic Health", "Bilirubin Total"): optimal_range_target("< 1.20; target 0.3 - 1.0", 0.1, 0.3, 1.0, 1.2),
    ("Metabolic Health", "Bilirubin Direct"): low_good_target("< 0.3; target <= 0.2", 0.2, 0.3),
    ("Metabolic Health", "ALP"): optimal_range_target("40 - 129; target 50 - 90", 40.0, 50.0, 90.0, 129.0),
    ("Metabolic Health", "LDH"): optimal_range_target("< 250; target 120 - 200", 100.0, 120.0, 200.0, 250.0),
    ("Metabolic Health", "Albumin"): high_good_target("35.00 - 52.00; target 45 - 52", 35.0, 45.0, 52.0),
    ("Metabolic Health", "Creatinine"): optimal_range_target("0.70 - 1.20; target 0.80 - 1.10", 0.70, 0.80, 1.10, 1.20),
    ("Metabolic Health", "Cystatin C"): optimal_range_target("0.51 - 1.05; target 0.60 - 0.90", 0.51, 0.60, 0.90, 1.05),
    ("Metabolic Health", "eGFR"): high_good_range_target("> 60.0; target 90 - 120", 60.0, 90.0, 120.0, 130.0),
    ("Metabolic Health", "Uric Acid"): optimal_range_target("3.4 - 7.0; target 3.5 - 5.5", 3.4, 3.5, 5.5, 7.0),

    # Cardiac health
    ("Cardiac Health & Coagulation", "Cholesterol LDL"): low_good_target("< 115; target < 70", 70.0, 115.0),
    ("Cardiac Health & Coagulation", "Cholesterol Non-HDL"): low_good_target("< 130; target < 100", 100.0, 130.0),
    ("Cardiac Health & Coagulation", "Cholesterol HDL"): high_good_range_target("> 40; target 55 - 80", 40.0, 55.0, 80.0, 100.0),
    ("Cardiac Health & Coagulation", "Cholesterol Total"): optimal_range_target("< 190; target 120 - 170", 100.0, 120.0, 170.0, 190.0),
    ("Cardiac Health & Coagulation", "Triglycerides"): low_good_target("< 150; target < 80", 80.0, 150.0),
    ("Cardiac Health & Coagulation", "Lipoprotein (a)"): low_good_target("< 75; target < 30", 30.0, 75.0),
    ("Cardiac Health & Coagulation", "ApoA1"): high_good_target("1.10 - 2.05; target >= 1.20", 1.10, 1.20),
    ("Cardiac Health & Coagulation", "ApoB"): low_good_target("< 1.0; target < 0.65", 0.65, 1.0),
    ("Cardiac Health & Coagulation", "Homocysteine"): low_good_target("< 10; target < 8", 8.0, 10.0),
    ("Cardiac Health & Coagulation", "NT-proBNP"): low_good_target("< 125; target < 50", 50.0, 125.0),
    ("Cardiac Health & Coagulation", "Creatine Kinase (CK)"): low_good_target("20 - 200; target <= 200", 200.0, 200.0, 20.0),
    ("Cardiac Health & Coagulation", "Myoglobin"): optimal_range_target("28.00 - 72.00; target 28 - 50", 28.0, 28.0, 50.0, 72.0),
    ("Cardiac Health & Coagulation", "D-dimer"): low_good_target("< 500; target < 250", 250.0, 500.0),
    ("Cardiac Health & Coagulation", "Fibrinogen"): optimal_range_target("2.0 - 4.0; target 2.0 - 3.2", 2.0, 2.0, 3.2, 4.0),
    ("Cardiac Health & Coagulation", "INR"): optimal_range_target("0.80 - 1.20; target 0.9 - 1.1", 0.8, 0.9, 1.1, 1.2),
    ("Cardiac Health & Coagulation", "APTT"): optimal_range_target("22.0 - 34.0; target 26 - 34", 22.0, 26.0, 34.0, 38.0),
    ("Cardiac Health & Coagulation", "PT"): optimal_range_target("10.0 - 15.0; target 10 - 13", 10.0, 10.0, 13.0, 15.0),
    ("Cardiac Health & Coagulation", "Prothrombin Index"): optimal_range_target("80 - 120; target 90 - 110", 80.0, 90.0, 110.0, 120.0),

    # Micronutrients
    ("Micronutrients", "Vitamin D3"): optimal_range_target("30 - 50; target 35 - 50", 30.0, 35.0, 50.0, 50.0),
    ("Micronutrients", "Vitamin B12"): optimal_range_target("197 - 771; target 400 - 900", 197.0, 400.0, 900.0, 1100.0),
    ("Micronutrients", "Ferritin"): optimal_range_target("30 - 400; target 50 - 150", 30.0, 50.0, 150.0, 400.0),
    ("Micronutrients", "Iron"): optimal_range_target("59 - 150; target 80 - 150", 59.0, 80.0, 150.0, 180.0),
    ("Micronutrients", "Transferrin"): optimal_range_target("2.00 - 3.60; target 2.2 - 3.2", 2.0, 2.2, 3.2, 3.6),
    ("Micronutrients", "Ceruloplasmin"): optimal_range_target("0.15 - 0.30; target 0.20 - 0.30", 0.15, 0.20, 0.30, 0.35),
    ("Micronutrients", "Folic Acid"): optimal_range_target("3.9 - 26.8; target 8 - 20", 3.9, 8.0, 20.0, 26.8),
    ("Micronutrients", "Magnesium"): optimal_range_target("1.60 - 2.60; target 2.0 - 2.3", 1.6, 2.0, 2.3, 2.6),
    ("Micronutrients", "Potassium"): optimal_range_target("3.5 - 5.1; target 4.0 - 4.8", 3.5, 4.0, 4.8, 5.1),
    ("Micronutrients", "Sodium"): optimal_range_target("136 - 145; target 138 - 142", 136.0, 138.0, 142.0, 145.0),
    ("Micronutrients", "Calcium (Total)"): optimal_range_target("8.60 - 10.00; target 9.0 - 9.8", 8.6, 9.0, 9.8, 10.0),
    ("Micronutrients", "Fosfor"): optimal_range_target("2.5 - 4.5; target 3.0 - 4.0", 2.5, 3.0, 4.0, 4.5),
    ("Micronutrients", "Iodine (Serum)"): optimal_range_target("40 - 80; target 40 - 80", 40.0, 40.0, 80.0, 80.0),
    ("Micronutrients", "Selenium"): optimal_range_target("50 - 120; target 90 - 120", 50.0, 90.0, 120.0, 150.0),
    ("Micronutrients", "Zinc"): optimal_range_target("9 - 18; target 11 - 18", 9.0, 11.0, 18.0, 22.0),
    ("Micronutrients", "Copper (Serum)"): optimal_range_target("560 - 1110; target 700 - 1100", 560.0, 700.0, 1100.0, 1110.0),
    ("Micronutrients", "Vitamin B6"): optimal_range_target("5.7 - 55.1; target 10 - 50", 5.7, 10.0, 50.0, 55.1),
    ("Micronutrients", "Vitamin B1"): optimal_range_target("33.1 - 60.7; target 33.1 - 55", 33.1, 33.1, 55.0, 60.7),
    ("Micronutrients", "Vitamin A"): optimal_range_target("0.3 - 0.7; target 0.4 - 0.7", 0.3, 0.4, 0.7, 0.8),
    ("Micronutrients", "Vitamin E"): optimal_range_target("5 - 20; target 8 - 18", 5.0, 8.0, 18.0, 20.0),
    ("Micronutrients", "Vitamin C"): optimal_range_target("4 - 15; target 6 - 15", 4.0, 6.0, 15.0, 20.0),

    # Inflammation, tumor, infectious, toxicology
    ("Immunology & Inflammation", "CRP (hs)"): low_good_target("< 5.0; target < 1", 1.0, 5.0),
    ("Immunology & Inflammation", "IL-6"): low_good_target("< 7.0; target < 2", 2.0, 7.0),
    ("Immunology & Inflammation", "Calprotectin (Circulating)"): low_good_target("< 2.0; target < 1", 1.0, 2.0),
    ("Immunology & Inflammation", "Anti-TPO"): low_good_target("< 34.0; target < 9", 9.0, 34.0),
    ("Immunology & Inflammation", "Anti-TG"): low_good_target("< 115.0; target < 20", 20.0, 115.0),
    ("Immunology & Inflammation", "ASO"): low_good_target("< 200; target < 200", 200.0, 200.0),
    ("Tumor Markers", "PSA Total"): low_good_target("< 4.0; target < 1.0", 1.0, 4.0),
    ("Tumor Markers", "CEA"): low_good_target("< 5.0; target < 3", 3.0, 5.0),
    ("Tumor Markers", "AFP (ng/ml)"): low_good_target("< 7.0; target < 5", 5.0, 7.0),
    ("Tumor Markers", "AFP (IU/ml)"): low_good_target("< 5.8; target < 5", 5.0, 5.8),
    ("Tumor Markers", "HCG-Beta"): low_good_target("< 2.60; target < 1", 1.0, 2.6),
    ("Tumor Markers", "CA 19-9"): low_good_target("< 34.0; target < 20", 20.0, 34.0),
    ("Tumor Markers", "S-100"): low_good_target("< 0.15; target < 0.10", 0.10, 0.15),
    ("Toxicology (Urine)", "Arsenic"): low_good_target("< 15.0; target < 15", 15.0, 15.0),
    ("Toxicology (Urine)", "Cadmium"): low_good_target("< 0.8; target < 0.2", 0.2, 0.8),
    ("Toxicology (Urine)", "Cobalt"): low_good_target("< 1.5; target < 1.0", 1.0, 1.5),
    ("Toxicology (Urine)", "Chromium"): low_good_target("< 0.6; target < 0.6", 0.6, 0.6),
    ("Toxicology (Urine)", "Nickel"): low_good_target("< 3.0; target < 1.0", 1.0, 3.0),
    ("Toxicology (Urine)", "Aluminum"): low_good_target("< 5.0; target < 5.0", 5.0, 5.0),
    ("Toxicology (Urine)", "Aluminum/Creatinine"): low_good_target("< 15; target < 15", 15.0, 15.0),
    ("Toxicology (Urine)", "Mercury"): low_good_target("< 1.0; target < 1.0", 1.0, 1.0),
    ("Toxicology (Urine)", "Mercury/Creatinine"): low_good_target("< 25; target < 5", 5.0, 25.0),
    ("Toxicology (Urine)", "Manganese"): low_good_target("< 1.5; target < 1.5", 1.5, 1.5),
    ("Toxicology (Urine)", "Lead"): low_good_target("< 20.0; target < 1.0", 1.0, 20.0),
    ("Toxicology (Urine)", "Lead/Creatinine"): low_good_target("< 25.0; target < 1.0", 1.0, 25.0),
    ("Toxicology (Urine)", "Glyphosate"): low_good_target("< 1.40; target < 1.40", 1.4, 1.4),

    # Stool markers
    ("Stool Analysis", "Alpha-1 Antitrypsin (Stool)"): low_good_target("< 27.50; target < 27.50", 27.5, 27.5),
    ("Stool Analysis", "Calprotectin (Stool)"): low_good_target("< 50.00; target < 50", 50.0, 50.0),
    ("Stool Analysis", "Pancreatic Elastase-1 (Stool)"): high_good_target(">= 200", 200.0, 200.0),
    ("Stool Analysis", "Stool Fat"): low_good_target("< 5.2; target < 5.2", 5.2, 5.2),
    ("Stool Analysis", "Stool Water"): optimal_range_target("68.5 - 82.3; target 68.5 - 82.3", 68.5, 68.5, 82.3, 82.3),
    ("Stool Analysis", "Stool Protein"): low_good_target("< 1.5; target < 1.5", 1.5, 1.5),
    ("Stool Analysis", "Stool Starch"): optimal_range_target("2.6 - 10.6; target 2.6 - 10.6", 2.6, 2.6, 10.6, 10.6),
    ("Stool Analysis", "Stool Sugar"): low_good_target("< 2.3; target < 2.3", 2.3, 2.3),
    ("Stool Analysis", "Bile Acids (Stool)"): optimal_range_target("0.46 - 9.96; target 0.46 - 9.96", 0.46, 0.46, 9.96, 9.96),
    ("Stool Analysis", "Secretory sIgA (Stool)"): optimal_range_target("510 - 2040; target 510 - 2040", 510.0, 510.0, 2040.0, 2040.0),
    ("Stool Analysis", "EPX (Stool)"): low_good_target("< 357.60; target < 357.60", 357.6, 357.6),
    ("Stool Analysis", "Beta-defensin (Stool)"): optimal_range_target("8.00 - 60.00; target 8 - 60", 8.0, 8.0, 60.0, 60.0),

    # Hormones
    ("Hormonal Panel", "Testosterone (Total)"): high_good_range_target("9.2 - 33.0; target 20 - 33", 9.2, 20.0, 33.0, 40.0),
    ("Hormonal Panel", "Testosterone (Free)"): optimal_range_target("9.10 - 32.20; target 15 - 30", 9.1, 15.0, 30.0, 32.2),
    ("Hormonal Panel", "Estradiol (E2)"): optimal_range_target("41 - 159; target 70 - 160", 41.0, 70.0, 160.0, 160.0),
    ("Hormonal Panel", "Prolactin"): optimal_range_target("4.04 - 15.20; target 5 - 15", 4.04, 5.0, 15.0, 20.0),
    ("Hormonal Panel", "Cortisol"): optimal_range_target("4.8 - 19.5; target 8 - 18", 4.8, 8.0, 18.0, 19.5),
    ("Hormonal Panel", "TSH"): optimal_range_target("0.27 - 4.20; target 0.5 - 2.5", 0.27, 0.5, 2.5, 4.2),
    ("Hormonal Panel", "Free T3 (FT3)"): optimal_range_target("3.10 - 6.80; target 4.5 - 6.2", 3.1, 4.5, 6.2, 6.8),
    ("Hormonal Panel", "Free T4 (FT4)"): optimal_range_target("11.90 - 21.60; target 14 - 18", 11.9, 14.0, 18.0, 21.6),
    ("Hormonal Panel", "LH"): optimal_range_target("1.70 - 8.60; target 2 - 8", 1.7, 2.0, 8.0, 8.6),
    ("Hormonal Panel", "FSH"): optimal_range_target("1.5 - 12.4; target 1.5 - 6", 1.5, 1.5, 6.0, 12.4),
    ("Hormonal Panel", "SHBG"): optimal_range_target("18.3 - 54.1; target 25 - 50", 18.3, 25.0, 50.0, 54.1),
    ("Hormonal Panel", "DHEA-SO4"): optimal_range_target("88.9 - 427; target 150 - 350", 88.9, 150.0, 350.0, 427.0),
    ("Hormonal Panel", "Progesterone"): low_good_target("< 0.474; target < 0.474", 0.474, 0.474),
    ("Hormonal Panel", "17-OH Progesterone"): optimal_range_target("0.37 - 2.87; target 0.7 - 2.5", 0.37, 0.7, 2.5, 2.87),
    ("Hormonal Panel", "17-Hydroxypregnenolone"): optimal_range_target("0.90 - 11.70; target 0.90 - 11.70", 0.90, 0.90, 11.70, 11.70),
    ("Hormonal Panel", "IGF-1"): optimal_range_target("61 - 271; target 100 - 220", 61.0, 100.0, 220.0, 271.0),
}

no_score_markers = {
    ("Tumor Markers", "PSA Free"),
    ("Tumor Markers", "PSA Free/Total Ratio"),
    ("Vitals & Functional Health", "Body Mass"),
    ("Vitals & Functional Health", "Height"),
    ("Vitals & Functional Health", "Bone"),
    ("Vitals & Functional Health", "Visceral Fat Index"),
    ("Vitals & Functional Health", "Maximum Heart Rate"),
    ("Vitals & Functional Health", "Nerve Health Score"),
    ("Vitals & Functional Health", "Max HRV"),
    ("Vitals & Functional Health", "Nighttime BP Pattern"),
    ("Vitals & Functional Health", "Average Sleeping HR (Oura)"),
    ("Vitals & Functional Health", "Mean Nightly Lowest HR (Oura)"),
    ("Vitals & Functional Health", "Average HRV (Sleep)"),
    ("Vitals & Functional Health", "Time in Bed"),
    ("Vitals & Functional Health", "Sleep Efficiency"),
    ("Vitals & Functional Health", "Sleep Latency"),
    ("Vitals & Functional Health", "Sleep Score"),
    ("Vitals & Functional Health", "Cardiovascular Age Difference (Oura)"),
    ("Urine Culture", "Colony Count"),
    ("Urine Culture", "Penicillin"),
    ("Urine Culture", "Levofloxacin"),
    ("Urine Culture", "Vancomycin"),
    ("Urine Culture", "Trimethoprim/Sulfamethoxazole"),
    ("Urine Culture", "Nitrofurantoin"),
}

def numeric_from_result(val_str):
    """Read a validated scalar; reporting limits stay in interval handling."""
    parsed = parse_result(val_str)
    if parsed is None or parsed.operator:
        return None
    try:
        value = float(parsed.value)
    except (OverflowError, ValueError):
        return None
    if not math.isfinite(value) or (value == 0 and parsed.value != 0):
        return None
    return value

def numeric_pair_from_result(val_str):
    if not isinstance(val_str, str) or val_str.count("/") != 1:
        return None
    numbers = [numeric_value(part) for part in val_str.split("/")]
    if any(number is None for number in numbers):
        return None
    return tuple(numbers)

def calculate_high_good_range_score(val, target):
    low = target["low"]
    optimal_min = target["optimal_min"]
    optimal_max = target["optimal_max"]
    high_limit = target.get("high_limit")

    if val < low:
        return 1.0 + ((low - val) / low) if low != 0 else 1.0

    if val < optimal_min:
        span = optimal_min - low
        if span <= 0:
            return 0.4
        return 1.0 - (((val - low) / span) * 0.6)

    if val <= optimal_max:
        return 0.35

    if high_limit is None:
        return 0.8

    if val <= high_limit:
        span = high_limit - optimal_max
        if span <= 0:
            return 1.2
        return 0.8 + (((val - optimal_max) / span) * 0.4)

    return 1.2 + ((val - high_limit) / high_limit) if high_limit != 0 else 1.2

def relative_distance(value, limit):
    return value / abs(limit) if limit != 0 else 1.0

def calculate_low_good_score(val, target):
    low_limit = target.get("low_limit")
    optimal_max = target["optimal_max"]
    high_limit = target["high_limit"]

    if low_limit is not None and val < low_limit:
        return 1.0 + relative_distance(low_limit - val, low_limit)

    if val <= optimal_max:
        return 0.35

    span = high_limit - optimal_max
    if val <= high_limit:
        if span <= 0:
            return 1.0
        return 0.35 + (((val - optimal_max) / span) * 0.65)

    return 1.0 + relative_distance(val - high_limit, high_limit)

def calculate_high_good_score(val, target):
    low_limit = target["low_limit"]
    optimal_min = target["optimal_min"]
    high_limit = target.get("high_limit")

    if high_limit is not None and val > high_limit:
        return 1.0 + relative_distance(val - high_limit, high_limit)

    if val >= optimal_min:
        return 0.35

    if val >= low_limit:
        span = optimal_min - low_limit
        if span <= 0:
            return 1.0
        return 1.0 - (((val - low_limit) / span) * 0.65)

    return 1.0 + relative_distance(low_limit - val, low_limit)

def calculate_optimal_range_score(val, target):
    low_limit = target["low_limit"]
    optimal_min = target["optimal_min"]
    optimal_max = target["optimal_max"]
    high_limit = target["high_limit"]

    if val < low_limit:
        return 1.0 + relative_distance(low_limit - val, low_limit)

    if val < optimal_min:
        span = optimal_min - low_limit
        if span <= 0:
            return 0.35
        return 1.0 - (((val - low_limit) / span) * 0.65)

    if val <= optimal_max:
        return 0.35

    if val <= high_limit:
        span = high_limit - optimal_max
        if span <= 0:
            return 1.0
        return 0.35 + (((val - optimal_max) / span) * 0.65)

    return 1.0 + relative_distance(val - high_limit, high_limit)

def calculate_target_score(val, target):
    target_type = target["type"]

    if target_type == "high_good_range":
        return calculate_high_good_range_score(val, target)
    if target_type == "low_good":
        return calculate_low_good_score(val, target)
    if target_type == "high_good":
        return calculate_high_good_score(val, target)
    if target_type == "optimal_range":
        return calculate_optimal_range_score(val, target)

    return None

def bounded_target_score(value, target):
    """Score a limit only when every possible value has one constant score."""
    # A half-line cannot fit inside a finite optimal interval. Only uncapped
    # one-sided target plateaus can establish a score without an exact value.
    if target["type"] == "low_good" and target.get("low_limit") is None:
        boundary = target["optimal_max"]
        if bound_within_reference(value, f"<= {boundary}") is True:
            return calculate_target_score(boundary, target)
    if target["type"] == "high_good" and target.get("high_limit") is None:
        boundary = target["optimal_min"]
        if bound_within_reference(value, f">= {boundary}") is True:
            return calculate_target_score(boundary, target)
    return None

def calculate_blood_pressure_score(val_str, target):
    pair = numeric_pair_from_result(val_str)
    if pair is None:
        return None

    systolic, diastolic = pair
    systolic_score = calculate_optimal_range_score(systolic, target["systolic"])
    diastolic_score = calculate_optimal_range_score(diastolic, target["diastolic"])
    return max(systolic_score, diastolic_score)

def target_reference(category, marker, ref):
    if category == MICROBIOTA_CATEGORY:
        return microbiota_reference(marker, ref)
    if category == "Vitals & Functional Health" and marker == "FFMI" and ref == "Prior mean":
        return ref  # Legacy Up/Baseline observations are not numeric FFMI values.
    if category == "Vitals & Functional Health" and vital_rule(marker):
        return guide_reference(category, marker, ref)
    target = target_overrides.get((category, marker))
    if target:
        return target["reference"]
    guidance = guide_reference(category, marker, ref)
    if guidance is not None:
        return guidance
    return ref or "-"

def is_inconclusive(value):
    return isinstance(value, str) and value.strip().casefold().startswith(("inconclusive", "equivocal"))


def is_pending(value):
    return isinstance(value, str) and value.strip().casefold() == "pending"


def qualitative_label(value):
    """Normalize a complete label without interpreting words inside other text."""
    return " ".join(str(value).split()).casefold()


def calculate_score(val_str, ref_range, category=None, marker=None):
    if category == MICROBIOTA_CATEGORY:
        return None
    if val_str in ["-", "—", None, ""]:
        return None
    if is_inconclusive(val_str) or is_pending(val_str):
        return None
    if category == "Vitals & Functional Health" and vital_rule(marker):
        return None  # The sourced rule owns both status and trend, including context.
    if (category, marker) in no_score_markers:
        return None

    target = target_overrides.get((category, marker))
    if is_bounded(val_str):
        return bounded_target_score(val_str, target) if target else None
    if target:
        if target["type"] == "blood_pressure":
            return calculate_blood_pressure_score(val_str, target)
        val = numeric_from_result(val_str)
        if val is None:
            return None
        score = calculate_target_score(val, target)
        if score is not None:
            return score
        
    # Match complete labels; negation or mixed findings must remain ungraded.
    text_val = qualitative_label(val_str)
    if text_val in {
        "non-reactive", "negative", "not detected", "absent", "normal", "normal sinus rhythm", "minor",
        "normal (no signs of valvular heart disease)", "normal (apex area)",
    }:
        return 0.0
    if text_val in ["positive", "reactive", "detected", "present"]:
        return 3.0

    val = numeric_from_result(val_str)
    if val is None:
        return None

    reference = parse_reference(ref_range)
    if isinstance(reference, tuple):
        low, high = (numeric_from_result(str(limit)) for limit in reference)
        if low is None or high is None:
            return None
        # Electrophoretic fractions/concentrations have reference intervals,
        # not a preferred midpoint. Keep the existing outside-range severity.
        # Labcorp: https://www.labcorp.com/tests/001487/protein-electrophoresis-serum
        if category == "Proteinogram" and low <= val <= high:
            return 0.8  # All results within the supplied interval are acceptable.
        target = (low + high) / 2.0
        half_width = (high - low) / 2.0
        if half_width == 0: return 0
        dist = abs(val - target) 
        score = dist / half_width 
        return score

    if reference is not None and reference.operator in {"<", "<="}:
        limit = numeric_from_result(str(reference.value))
        if limit is None:
            return None
        if val <= limit:
            return (val / limit) * 1.0 if limit != 0 else 0.0
        else:
            return 1.0 + (val - limit) / limit if limit != 0 else 1.0

    if reference is not None and reference.operator in {">", ">="}:
        limit = numeric_from_result(str(reference.value))
        if limit is None:
            return None
        optimum = limit * 2.0
        if val >= limit:
            if val >= optimum: return 0.0
            return 1.0 - ((val - limit) / (optimum - limit))
        else:
            return 1.0 + ((limit - val) / limit) if limit != 0 else 1.0
            
    # Missing/unrecognized reference text cannot establish a healthy result.
    return None

def qualitative_status(value):
    """Color completed qualitative results without assigning a severity score."""
    text = qualitative_label(value)
    if text in {"negative", "not detected", "non-reactive", "absent"} or re.fullmatch(r"negative at 1:\d+", text):
        return ("#00008b", "🔵", "Negative / not detected")
    if text in {"positive", "detected", "reactive", "present"}:
        return ("#a84a00", "🟠", "Detected / present; qualitative result")
    if text in {"equivocal", "equivocal (+)"}:
        return ("#927000", "🟡", "Equivocal laboratory result; not confirmed positive")
    return NEUTRAL

def bounded_status(value, reference):
    """Describe a proven reference relation without grading its magnitude."""
    within = bound_within_reference(value, reference)
    if within is True:
        return ("#006400", "🟢", "Reported limit is within the laboratory reference; exact value unknown")
    if within is False:
        return ("#a84a00", "🟠", "Reported limit is outside the laboratory reference; magnitude unknown")
    return NEUTRAL


# Preserve the established endpoint colors for these reviewed laboratory rows.
# This is a display policy only: limits still use interval scores for trends.
limit_endpoint_color_markers = {
    ("Urine Chemistry", "Urine Albumin (Microalbuminuria)"),
    ("Immunology & Inflammation", "tTG IgA"),
    ("Immunology & Inflammation", "DGP IgG"),
    ("Immunology & Inflammation", "Rheumatoid Factor (RF)"),
    ("Immunology & Inflammation", "Anti-CCP"),
    ("Immunology & Inflammation", "TSH Receptor Antibodies (TRAb)"),
    ("Infectious Diseases", "Chlamydia IgG"),
    ("Infectious Diseases", "HSV IgM"),
    ("Stool Analysis", "Lactoferrin (Stool)"),
    ("Stool Analysis", "M2-PK (Stool)"),
}


def calculate_display_score(value, reference, category=None, marker=None):
    """Keep reviewed cell colors separate from numeric and interval analysis."""
    score = calculate_score(value, reference, category, marker)
    if score is not None or (category, marker) not in limit_endpoint_color_markers:
        return score
    parsed = parse_result(value)
    if parsed is None or parsed.operator not in {"<", "<="}:
        return None
    return calculate_score(str(parsed.value), reference, category, marker)


def format_cell_html(val, ref, category=None, marker=None, context=None):
    status = guide_status(category, marker, val, context)
    if status is not None:
        return format_status(val, status, show_neutral=True)
    score = calculate_display_score(val, ref, category, marker)
    if score is None:
        if is_bounded(val) and (category, marker) not in no_score_markers and category != MICROBIOTA_CATEGORY:
            return format_status(val, bounded_status(val, ref))
        return format_status(val, qualitative_status(val))
    color, emoji = get_color_hex(score)
    target = target_overrides.get((category, marker))
    arrow = "" if target and target["type"] == "blood_pressure" else get_direction(val, ref)
    suffix = f" {arrow}" if arrow else ""
    return f'<span style="color:{readable_text_color(color)}; font-weight:bold;">{emoji} {escape(compact_measurement(val))}{suffix}</span>'

def format_cell_md(val, ref, category=None, marker=None, context=None):
    status = guide_status(category, marker, val, context)
    if status is not None:
        return format_status(val, status, markdown=True, show_neutral=True)
    score = calculate_display_score(val, ref, category, marker)
    if score is None:
        if is_bounded(val) and (category, marker) not in no_score_markers and category != MICROBIOTA_CATEGORY:
            return format_status(val, bounded_status(val, ref), markdown=True)
        return format_status(val, qualitative_status(val), markdown=True)
    _, emoji = get_color_hex(score)
    target = target_overrides.get((category, marker))
    arrow = "" if target and target["type"] == "blood_pressure" else get_direction(val, ref)
    suffix = f" {arrow}" if arrow else ""
    literal = compact_measurement(val)
    if is_bounded(val):
        literal = classification_text(literal, markdown=True)
    return f'{emoji} {literal}{suffix}'

def format_urinalysis_value(val_str, ref_range):
    if val_str in ["-", "—", None, ""]:
        return None
    
    # Match complete labels, not substrings such as "normal" in "abnormal".
    text_val = qualitative_label(val_str)
    
    # Optimal / Perfect values (Blue)
    optimal_terms = [
        "not detected", "absent", "normal", "clear", "negative", "non-reactive", "neg", 
        "light yellow", "yellow", "pale yellow", "słomkowy"
    ]
    if text_val in optimal_terms:
        return "#00008b", "🔵" # Dark Blue (Optimal)
        
    # Bad / Abnormal values (Red)
    bad_terms = ["present", "detected", "cloudy", "turbid", "bloody", "obecne", "liczne", "mętny", "krwisty"]
    if text_val in bad_terms:
        return "#dc3545", "🔴" # Red

    if is_bounded(val_str):
        within = bound_within_reference(val_str, ref_range)
        if within is True:
            return "#006400", "🟢"
        if within is False:
            return "#a84a00", "🟠"
        return "#000000", ""

    # Numeric checks for specific gravity, ph etc.
    val = numeric_value(val_str)
    if val is not None:
        
        # pH
        if "5 - 8" in ref_range:
            if 5.0 <= val <= 8.0: return "#006400", "🟢"
            return "#ffa500", "🟠"
            
        # Specific Gravity
        if "1.005 - 1.03" in ref_range:
            if 1.005 <= val <= 1.030: return "#006400", "🟢"
            return "#ffa500", "🟠"
            
    return "#000000", "" # Default black, no emoji

def format_cell_html_urine(val, ref):
    result = format_urinalysis_value(val, ref)
    if result is None:
        return val
    color, emoji = result
    if not emoji:
        return format_status(val, NEUTRAL)
    return f'<span style="color:{readable_text_color(color)}; font-weight:bold;">{emoji} {escape(compact_measurement(val))}</span>'

def format_cell_md_urine(val, ref):
    result = format_urinalysis_value(val, ref)
    if result is None:
        return val
    _, emoji = result
    if not emoji:
        return format_status(val, NEUTRAL, markdown=True)
    literal = compact_measurement(val)
    if is_bounded(val):
        literal = classification_text(literal, markdown=True)
    return f'{emoji} {literal}'

# Data Reorganized
# Using "-" for missing values as requested
historical_date_columns = ["2026-07", "2026-01", "2025-05", "2025-01"]
followup_date_columns = sorted({"2026-11", "2026-09", "2026-08", *synced_monthly["months"], *synced_monthly.get("categorical_months", {})} - set(historical_date_columns), reverse=True)
date_columns = sorted({*followup_date_columns, *historical_date_columns,
                       *(result["date"] for result in HISTORICAL_LABS)}, reverse=True)
missing_values = {"-", None, ""}

def split_result_row(row):
    expected_len = 1 + len(date_columns) + 2
    if len(row) != expected_len:
        raise ValueError(f"Unexpected row shape for {row[0]!r}: expected {expected_len}, got {len(row)}")
    values = row[1:1 + len(date_columns)]
    unit = row[1 + len(date_columns)]
    ref = row[2 + len(date_columns)]
    return row[0], values, unit, ref

def active_date_indexes(rows):
    return [
        idx
        for idx in range(len(date_columns))
        if any(split_result_row(row)[1][idx] not in missing_values for row in rows)
    ]

trend_definitions = {
    "Breakthrough": {
        "description": "Vast improvement",
        "emoji": "💎",
    },
    "Major Improvement": {
        "description": "Strong improvement",
        "emoji": "🔵",
    },
    "Improvement": {
        "description": "Slight improvement",
        "emoji": "🟢",
    },
    "Stable": {
        "description": "Mostly stable",
        "emoji": "⚪",
    },
    "Mild Worsening": {
        "description": "Slight worsening",
        "emoji": "🟡",
    },
    "Major Decline": {
        "description": "Strong worsening",
        "emoji": "🟠",
    },
    "Critical Decline": {
        "description": "Severe worsening",
        "emoji": "🔴",
    },
}

slight_improvement_score_delta = 0.06
slight_worsening_score_delta = 0.12
slight_directional_improvement_percent_delta = 0.075

# Paired BP display sensitivity in mmHg, not a clinical significance threshold.
blood_pressure_trend_min_change = 3.0

# Display filters, not assay precision estimates or clinical significance
# thresholds. Require both a relative change and a change in the row's units.
# Other explicit directional lab targets use 7.5% of their target boundary.
lab_directional_change_floors = {
    ("Cardiac Health & Coagulation", "ApoB"): 0.02,  # g/L
    ("Cardiac Health & Coagulation", "Cholesterol LDL"): 5.0,  # mg/dL
    ("Cardiac Health & Coagulation", "Cholesterol Non-HDL"): 5.0,  # mg/dL
    ("Cardiac Health & Coagulation", "Triglycerides"): 5.0,  # mg/dL
    ("Metabolic Health", "Insulin"): 1.0,  # uIU/mL
    ("Immunology & Inflammation", "CRP (hs)"): 0.2,  # mg/L
}


def has_symmetric_lab_direction(category, marker):
    target = target_overrides.get((category, marker))
    return (category not in {"Vitals & Functional Health", "Tumor Markers", "Infectious Diseases"}
            and target is not None
            and target["type"] in {"low_good", "high_good", "high_good_range"})


def lab_directional_percent_delta(current_val, previous_val, target, category, marker):
    """Symmetric directional signal, guarded by the existing target policy."""
    scale = max(abs(current_val), abs(previous_val))
    if not scale:
        return 0.0
    target_type = target["type"]
    lower_guard = target.get("low_limit", target.get("low"))
    upper_guard = target.get("high_limit")
    if lower_guard is not None and min(current_val, previous_val) < lower_guard:
        return None
    if target_type != "low_good" and upper_guard is not None and max(current_val, previous_val) > upper_guard:
        return None
    if target_type == "high_good_range" and max(current_val, previous_val) > target["optimal_max"]:
        return None

    current_score = calculate_target_score(current_val, target)
    previous_score = calculate_target_score(previous_val, target)
    if current_score is None or previous_score is None:
        return None
    direction = -1 if target_type == "low_good" else 1
    change = direction * (current_val - previous_val)
    score_change = previous_score - current_score
    # A numerical direction cannot override an improvement/deterioration in
    # distance from the guarded target (including low-value overshoots).
    if change * score_change < -1e-12:
        return None
    boundary = target["optimal_max"] if target_type == "low_good" else target["optimal_min"]
    floor = lab_directional_change_floors.get(
        (category, marker), abs(boundary) * slight_directional_improvement_percent_delta,
    )
    if abs(change) + 1e-12 < floor:
        return 0.0
    return change / scale

def trend_score(value, ref, category, marker=None):
    if category == MICROBIOTA_CATEGORY:
        return None
    if is_inconclusive(value) or is_pending(value):
        return None
    if value in missing_values or ref in missing_values or ref == "-":
        return None

    score = calculate_score(value, ref, category, marker)
    if score is not None:
        return score

    text_value = qualitative_label(value)
    optimal_terms = [
        "not detected", "absent", "normal", "clear", "negative", "non-reactive", "neg",
        "light yellow", "yellow", "pale yellow"
    ]
    bad_terms = ["present", "detected", "cloudy", "turbid", "bloody", "positive", "reactive"]

    if text_value in optimal_terms:
        return 0.0
    if text_value in bad_terms:
        return 3.0

    return None

def numeric_value(value):
    return numeric_from_result(value)

def target_directional_percent_delta(current_val, previous_val, target):
    if previous_val == 0:
        return None

    current_score = calculate_target_score(current_val, target)
    previous_score = calculate_target_score(previous_val, target)
    if current_score is None or previous_score is None:
        return None

    # Directional trend only adds signal when the value moves in the intended
    # direction without worsening the target score.
    if current_score > previous_score + 1e-9:
        return None

    target_type = target["type"]
    if target_type == "low_good":
        return (previous_val - current_val) / abs(previous_val)

    if target_type == "high_good":
        high_limit = target.get("high_limit")
        if high_limit is not None and current_val > high_limit:
            return None
        return (current_val - previous_val) / abs(previous_val)

    if target_type == "high_good_range":
        if current_val > target["optimal_max"]:
            return None
        return (current_val - previous_val) / abs(previous_val)

    return None

def directional_percent_delta(current, previous, ref, category=None, marker=None):
    if is_bounded(current) or is_bounded(previous):
        return None  # A reporting limit is not an exact measured value.
    current_val = numeric_value(current)
    previous_val = numeric_value(previous)
    if current_val is None or previous_val is None:
        return None

    target = target_overrides.get((category, marker))
    if target:
        if has_symmetric_lab_direction(category, marker):
            return lab_directional_percent_delta(current_val, previous_val, target, category, marker)
        return target_directional_percent_delta(current_val, previous_val, target)

    if previous_val == 0:
        return None
    reference = parse_reference(ref)
    if isinstance(reference, tuple) or reference is None:
        return None
    if reference.operator in {"<", "<="}:
        return (previous_val - current_val) / abs(previous_val)

    if reference.operator in {">", ">="}:
        return (current_val - previous_val) / abs(previous_val)

    return None

def classify_trend(values, ref, category, marker=None):
    if category == "Vitals & Functional Health":
        # Do not skip a newer uninterpretable vital to compare older readings.
        values = [value for value in values if value not in missing_values][:2]
    if category == "Stool Analysis" and marker in STOOL_RESIDUE_MARKERS:
        ranks = []
        for value in values:
            if value in missing_values:
                continue
            rank = stool_residue_rank(category, marker, value)
            if rank is None:
                return None
            ranks.append(rank)
            if len(ranks) == 2:
                if ranks[0] < ranks[1]:
                    return "Improvement"
                if ranks[0] > ranks[1]:
                    return "Mild Worsening"
                return "Stable"
        return None

    latest = [value for value in values if value not in missing_values][:2]
    if (len(latest) == 2 and (category, marker) not in no_score_markers
            and category not in {"Vitals & Functional Health", MICROBIOTA_CATEGORY}
            and bounded_comparison(*latest) == "same_bound"
            and bound_within_reference(latest[0], ref) is not None):
        return "Stable"  # Same reported reference category, not equal measurements.

    comparable = []
    for value in values:
        if value in missing_values:
            continue
        # An uninterpretable reading must not display a trend from older results.
        if is_inconclusive(value) or is_pending(value):
            return None
        score = trend_score(value, ref, category, marker)
        if score is None:
            return None
        comparable.append((value, score))
        if len(comparable) == 2:
            break

    if len(comparable) < 2:
        return None

    # Scores are health-distance values: lower is better, higher is worse.
    current_value, current_score = comparable[0]
    previous_value, previous_score = comparable[1]
    if is_bounded(current_value) or is_bounded(previous_value):
        comparison = bounded_comparison(current_value, previous_value)
        if comparison is None:
            return None
        if comparison == "same_bound":
            return "Stable"  # Same reported category, not equal exact values.
    if category == "Vitals & Functional Health" and marker == "Blood Pressure":
        current_pair = numeric_pair_from_result(current_value)
        previous_pair = numeric_pair_from_result(previous_value)
        # A small move across a preferred-target boundary is not a directional
        # trend. Both components must be small; value colors remain separate.
        if current_pair is not None and previous_pair is not None and all(
            abs(current - previous) + 1e-12 < blood_pressure_trend_min_change
            for current, previous in zip(current_pair, previous_pair)
        ):
            return "Stable"
    delta = previous_score - current_score
    percent_delta = directional_percent_delta(current_value, previous_value, ref, category, marker)

    if delta >= 1.00:
        return "Breakthrough"
    if delta >= 0.30:
        return "Major Improvement"

    if delta <= -1.00:
        return "Critical Decline"
    if delta <= -0.30:
        return "Major Decline"

    if delta >= slight_improvement_score_delta:
        return "Improvement"
    if percent_delta is not None and percent_delta >= slight_directional_improvement_percent_delta:
        return "Improvement"

    if delta <= -slight_worsening_score_delta:
        return "Mild Worsening"
    if (has_symmetric_lab_direction(category, marker) and percent_delta is not None
            and percent_delta <= -slight_directional_improvement_percent_delta):
        return "Mild Worsening"

    return "Stable"

def format_trend_html(values, ref, category, marker=None):
    raw_change = unscored_change(values, ref, category, marker)
    if raw_change is not None:
        return raw_change
    trend = classify_trend(values, ref, category, marker)
    if trend is None:
        return vitals_trend(values, marker) if category == "Vitals & Functional Health" else "-"

    definition = trend_definitions[trend]
    latest = [value for value in values if value not in missing_values][:2]
    if trend == "Stable" and len(latest) == 2 and bounded_comparison(*latest) == "same_bound":
        return f'<span title="Same reported limit; actual change unknown">{definition["emoji"]}</span>'
    return definition["emoji"]

def format_trend_md(values, ref, category, marker=None):
    raw_change = unscored_change(values, ref, category, marker)
    if raw_change is not None:
        return raw_change
    trend = classify_trend(values, ref, category, marker)
    if trend is None:
        return vitals_trend(values, marker) if category == "Vitals & Functional Health" else "-"

    definition = trend_definitions[trend]
    return definition["emoji"]

def unscored_change(values, ref, category, marker):
    if category not in {"Vitals & Functional Health", MICROBIOTA_CATEGORY}:
        return None
    if marker == "Height":
        return "-"
    if category == MICROBIOTA_CATEGORY:
        return numerical_change(values)
    goal_dates = body_measurement_goal_comparisons.get(marker)
    if goal_dates:
        observed_dates = tuple(month for month, value in zip(date_columns, values)
                               if value not in missing_values)[:2]
        if observed_dates == goal_dates and numerical_change(values).startswith("↓"):
            return "🟢"
    if vital_rule(marker):
        return vitals_trend(values, marker, vital_contexts)
    if (category, marker) in no_score_markers:
        return vitals_trend(values, marker)
    # New provider classifications are display guidance, not legacy health scores.
    if any(guide_status(category, marker, value) is not None for value in values):
        return vitals_trend(values, marker)
    return None


def category_has_trends(rows, category):
    for row in rows:
        name, values, _, ref = split_result_row(row)
        if sum(value not in missing_values for value in values) < 2:
            continue
        if format_trend_md(values, target_reference(category, name, ref), category, name) != "-":
            return True
    return False

def note_numbers(category, row_name, target, date=None):
    numbers = []
    for number, note in enumerate(result_notes.get(category, []), start=1):
        for marker in note["markers"]:
            rows = marker.get("rows", [marker.get("row")])
            targets = marker.get("targets", [marker.get("target")])
            dates = marker.get("dates")

            if row_name not in rows or target not in targets:
                continue
            if target == "value" and dates is not None and date not in dates:
                continue

            numbers.append(number)
            break
    return numbers

def note_sup_html(numbers):
    if not numbers:
        return ""
    return f"<sup>{','.join(str(number) for number in numbers)}</sup>"

def add_note_sup_html(cell, numbers):
    sup = note_sup_html(numbers)
    if not sup:
        return cell

    match = re.match(r'^(\S+)(.*)$', cell)
    if match:
        leading, rest = match.groups()
        if leading in {"🔵", "🟢", "🟡", "🟠", "🔴", "⚪", "💎"}:
            return f"{leading}{sup}{rest}"

    cell = cell.replace(" ↑</span>", f"{sup} ↑</span>")
    cell = cell.replace(" ↓</span>", f"{sup} ↓</span>")
    if sup in cell:
        return cell

    return f"{cell}{sup}"

def note_sup_md(numbers):
    if not numbers:
        return ""
    return f"<sup>{','.join(str(number) for number in numbers)}</sup>"

def add_note_sup_md(cell, numbers):
    sup = note_sup_md(numbers)
    if not sup:
        return cell

    match = re.match(r'^(\S+)(\s+.*)$', cell)
    if match:
        leading, rest = match.groups()
        if leading in {"🔵", "🟢", "🟡", "🟠", "🔴", "⚪", "💎"}:
            return f"{leading}{sup}{rest}"

    return f"{cell}{sup}"

def render_result_notes_html(category):
    notes = result_notes.get(category, [])
    if not notes:
        return ""

    html = "<div class='table-notes'>"
    for number, note in enumerate(notes, start=1):
        html += f"<p><sup>{number}</sup> {note['text']}</p>"
    html += "</div>"
    return html

def render_result_notes_md(category):
    notes = result_notes.get(category, [])
    if not notes:
        return ""

    md = "\n**Notes:**\n"
    for number, note in enumerate(notes, start=1):
        md += f"<sup>{number}</sup> {note['text']}\n"
    return md

# Historical lab tuples retain their original four date columns. Dated lab
# follow-ups are merged below without carrying missing results forward.
# ALAB FloraGen / GA-map Dysbiosis Test Lx v2: one stool specimen, not a monthly mean.
# Collected 2026-07-07, received 2026-07-09, report issued 2026-08-04.
# Marker positions were transcribed visually and checked against the PDF dot coordinates.
# The unnumbered central reference column is encoded as 0; these are not percentages.
microbiota_summary = [
    ("Dysbiosis Index", "3 (mild dysbiosis)", "index (1-5)", "1-2: reference profile"),
    ("Bacterial Diversity", "As expected", "Lab classification", "As expected"),
]
microbiota_groups = [
    ("A1", "Major intestinal bacterial groups", "Within reference profile"),
    ("A2", "Diverse intestinal bacterial populations", "Within reference profile"),
    ("B1", "Animal-product-associated bacteria", "Slightly altered"),
    ("C1", "Complex-carbohydrate degraders", "Slightly altered"),
    ("C2", "Lactic acid bacteria and probiotics", "Within reference profile"),
    ("D1", "Akkermansia / mucosal-integrity marker", "Within reference profile"),
    ("D2", "Main short-chain fatty acid producers", "Slightly altered"),
    ("E1", "Ruminococcus gnavus marker", "Within reference profile"),
    ("E2", "Bacteroides fragilis marker", "Within reference profile"),
    ("E3", "Facultative anaerobes", "Slightly altered"),
    ("E4", "Oral-colonizing bacteria", "Slightly altered"),
    ("E5", "Urogenital, respiratory and skin-associated bacteria", "Within reference profile"),
]
microbiota_marker_categories = {
    "A": "Common commensal bacteria",
    "B": "Animal-product-associated bacteria",
    "C": "Cross-feeding bacteria",
    "D": "Bacteria grouped as anti-inflammatory by the lab",
    "E": "Bacteria grouped as pro-inflammatory or opportunistic by the lab",
}
# ID, original report name, functional group, signed chart position, PDF page.
microbiota_markers = [
    (300, 'Various Bacillota', 'A1', 0, 2),
    (206, 'Various Bacteroidota', 'A1', 0, 2),
    (100, 'Various Actinomycetota', 'A2', 0, 2),
    (302, 'Various Bacilli', 'A2', 0, 2),
    (305, 'Various Clostridia & Negativicutes', 'A2', -1, 2),
    (331, 'Various Bacillales & Lachnospirales', 'A2', 0, 2),
    (201, 'Alistipes spp.', 'B1', -1, 2),
    (202, 'Alistipes onderdonkii', 'B1', 1, 2),
    (205, 'Bacteroides xylanisolvens', 'C1', 3, 3),
    (207, 'Bacteroides stercoris', 'C1', 0, 3),
    (208, 'Bacteroides zoogleoformans', 'C1', 0, 3),
    (209, 'Parabacteroides johnsonii', 'C1', 0, 3),
    (210, 'Parabacteroides spp.', 'C1', 1, 3),
    (306, '[Clostridium] methylpentosum', 'C1', 0, 3),
    (316, '[Eubacterium] siraeum', 'C1', 0, 3),
    (323, 'Ruminococcus bromii', 'C1', 0, 3),
    (332, '[Bacteroides] pectinophilus', 'C1', 0, 3),
    (103, 'Bifidobacteriaceae', 'C2', 0, 3),
    (319, 'Pediococcus & Ligilactobacillus ruminis', 'C2', 0, 3),
    (320, 'Lactobacillaceae', 'C2', 0, 3),
    (321, 'Lactobacillus acidophilus & L. acetotolerans', 'C2', 0, 3),
    (325, 'Streptococcus agalactiae & Blautia wexlerae', 'C2', 0, 3),
    (326, 'Streptococcus thermophilus, S. gordonii & S. sanguinis', 'C2', 0, 3),
    (327, 'Streptococcus salivarius group & S. mutans', 'C2', 0, 3),
    (701, 'Akkermansia muciniphila', 'D1', 0, 4),
    (304, 'Catenibacterium mitsuokai', 'D2', 1, 4),
    (307, 'Clostridium sp. L2-50', 'D2', 0, 4),
    (308, 'Coprobacillus cateniformis', 'D2', 0, 4),
    (310, 'Dialister spp.', 'D2', 0, 4),
    (312, 'Dorea spp., Blautia faecicola & Mediterraneibacter massiliensis', 'D2', 1, 4),
    (313, 'Holdemanella biformis', 'D2', 0, 4),
    (314, 'Anaerobutyricum hallii & A. soehngenii', 'D2', -1, 4),
    (315, 'Agathobacter rectalis', 'D2', 0, 4),
    (317, 'Faecalibacterium prausnitzii', 'D2', 0, 4),
    (318, 'Various Lachnospiraceae & Clostridiaceae', 'D2', 0, 4),
    (330, 'Various Veillonellales, Lachnospirales & Eubacteriales', 'D2', -2, 4),
    (322, 'Phascolarctobacterium faecium', 'D2', 3, 4),
    (324, 'Ruminococcus gnavus', 'E1', 1, 5),
    (203, 'Bacteroides fragilis', 'E2', 0, 5),
    (500, 'Various Pseudomonadota', 'E3', 1, 5),
    (502, 'Enterobacter, Cronobacter, Citrobacter & Salmonella', 'E3', 0, 5),
    (504, 'Escherichia, Shigella, Citrobacter koseri', 'E3', 1, 5),
    (101, 'Various Actinomycetaceae & Corynebacteriaceae', 'E4', 0, 5),
    (311, 'Dialister invisus & Megasphaera micronuciformis', 'E4', 0, 5),
    (328, 'Streptococcus mitis group', 'E4', 2, 5),
    (329, 'Streptococcus viridans group', 'E4', 0, 5),
    (501, 'Acinetobacter junii', 'E5', 0, 5),
    (601, 'Metamycoplasma spp.', 'E5', 0, 5),
]


def microbiota_marker_name(marker):
    return f"{marker[0]} - {marker[1]}"


def microbiota_group_name(group):
    return f"{group[0]}. {group[1]}"


microbiota_source_rows = [
    (name, value, "-", "-", "-", unit, reference)
    for name, value, unit, reference in microbiota_summary
] + [
    (microbiota_group_name(group), group[2], "-", "-", "-", "Lab classification", "-")
    for group in microbiota_groups
] + [
    (microbiota_marker_name(marker), f"{marker[3]:+d}" if marker[3] else "0",
     "-", "-", "-", "Chart position", "-")
    for marker in microbiota_markers
]

data = {
    "Biological Age": [
        ("Biological Age", "-", "29.0", "-", "-", "years", "< 34.9"),
        ("Chronological Age", "-", "34.9", "-", "-", "years", "-"),
        ("Age Difference", "-", "-5.9", "-", "-", "years", "-10.0 - 0.0"),
        ("Relative Difference", "-", "-16.9", "-", "-", "%", "-30.0 - 0.0"),
        ("Relative Difference (>18)", "-", "-34.9", "-", "-", "%", "-50.0 - 0.0")
    ],
    "Vitals & Functional Health": [
        ("Blood Pressure", "108/70", "-", "-", "-", "mmHg", "< 120 / < 80"),
        ("Nighttime BP Dip", "16.7", "-", "-", "-", "%", "10 - 20"),
        ("Nighttime BP Pattern", "-", "-", "-", "-", "Status", "-"),
        ("Resting Heart Rate", "~65", "-", "-", "-", "bpm", "60 - 100"),
        ("Sleeping Heart Rate", "56", "-", "-", "-", "bpm", "40 - 80"),
        ("Average Sleeping HR (Oura)", "-", "-", "-", "-", "bpm", "-"),
        ("Mean Nightly Lowest HR (Oura)", "-", "-", "-", "-", "bpm", "-"),
        ("Maximum Heart Rate", "190", "-", "-", "-", "bpm", "-"),
        ("ECG Rhythm", "normal sinus rhythm", "-", "-", "-", "Status", "normal sinus rhythm"),
        ("ECG Heart Rate", "68", "-", "-", "-", "bpm", "50 - 100"),
        ("Heart Sounds", "normal (no signs of valvular heart disease)", "-", "-", "-", "Status", "normal"),
        ("PWV", "5.8", "-", "-", "-", "m/s", "< 10"),
        ("VO2max", "43", "-", "-", "-", "ml/kg/min", "> 35"),
        ("Cardiovascular Age Difference (Oura)", "-", "-", "-", "-", "years", "-"),
        ("Respiratory Rate (Sleep)", "12.4", "-", "-", "-", "/min", "12 - 20"),
        ("Body Mass", "83", "-", "-", "-", "kg", "-"),
        ("Height", "-", "-", "-", "-", "cm", "-"),
        ("BMI", "25.6", "-", "-", "-", "kg/m^2", "18.5 - 24.9"),
        ("Body Fat", "17.4", "-", "-", "-", "%", "10 - 20"),
        ("Muscle", "78.6", "-", "-", "-", "%", "> 70"),
        ("Bone", "-", "-", "-", "-", "%", "-"),
        ("Visceral Fat Index", "-", "-", "-", "-", "index", "-"),
        ("Temperature", "36.9", "-", "-", "-", "C", "36.1 - 37.2"),
        ("Sleep Apnea AHI", "2", "-", "-", "-", "events/h", "< 5"),
        ("Nerve Health Score", "70", "-", "-", "-", "score", "-"),
        ("Max HRV", "48", "-", "-", "-", "ms", "-"),
        ("Average HRV (Sleep)", "-", "-", "-", "-", "ms", "-"),
        ("Sleep Duration", "8", "-", "-", "-", "h", ">= 7"),
        ("Time in Bed", "-", "-", "-", "-", "h", "-"),
        ("Sleep Efficiency", "-", "-", "-", "-", "%", "-"),
        ("Sleep Latency", "-", "-", "-", "-", "min", "-"),
        ("Sleep Score", "-", "-", "-", "-", "score", "-"),
        ("REM Sleep", "2", "-", "-", "-", "h", "1.5 - 2.3"),
        ("Deep Sleep", "1", "-", "-", "-", "h", "about 1 - 2"),
        ("Stress", "minor", "-", "-", "-", "", "low/minor")
    ],
    "Morphology": [
        ("Hemoglobin", "15.80", "15.40", "16.00", "15.70", "g/dL", "13.0 - 18.0"),
        ("Hematocrit", "45.9", "45.9", "46.6", "47.1", "%", "40 - 52"),
        ("Erythrocytes", "5.3", "5.20", "5.37", "5.31", "10^6/ul", "4.5 - 6.5"),
        ("MCV", "86.8", "87.8", "86.8", "88.7", "fL", "80 - 98"),
        ("MCH", "29.9", "29.4", "29.8", "29.6", "pg", "27 - 32"),
        ("MCHC", "34.4", "33.6", "34.3", "33.3", "g/dL", "31 - 37"),
        ("RDW-CV", "13.4", "12.5", "12.9", "12.9", "%", "11.5 - 14.5"),
        ("RDW-SD", "42.0", "40.8", "-", "41.7", "fL", "35.1 - 43.9"),
        ("Leukocytes", "7.0", "7.7", "5.5", "9.1", "10^3/ul", "4.0 - 11.0"),
        ("Neutrophils", "2.7", "2.3", "2.22", "3.83", "10^9/L", "1.9 - 7"),
        ("Neutrophils %", "39.10", "30.50", "40.30", "42.10", "%", "45 - 70"),
        ("Lymphocytes", "2.9", "3.9", "2.3", "3.6", "10^9/L", "1.5 - 4.5"),
        ("Lymphocytes %", "41.6", "50.3", "40.9", "39.5", "%", "25 - 45"),
        ("Monocytes", "0.7", "0.9", "0.56", "1.01", "10^9/L", "0.1 - 0.9"),
        ("Monocytes %", "10.4", "11.9", "10.1", "11.1", "%", "2 - 9"),
        ("Eosinophils", "0.5", "0.5", "0.42", "0.55", "10^9/L", "< 0.5"),
        ("Eosinophils %", "7.7", "6.5", "7.6", "6.0", "%", "0.00 - 5.00"),
        ("Basophils", "0.1", "0.1", "0.05", "0.08", "10^9/L", "0.00 - 0.10"),
        ("Basophils %", "0.9", "0.7", "0.9", "0.9", "%", "0.00 - 1.00"),
        ("Immature Granulocytes", "0.0", "0.0", "0.01", "0.04", "10^9/L", "< 0.04"),
        ("Immature Granulocytes %", "0.3", "0.1", "0.2", "0.4", "%", "0.0 - 0.5"),
        ("Platelets", "230.0", "265", "228", "305", "10^3/ul", "150 - 400"),
        ("PCT", "0.25", "0.30", "-", "0.31", "%", "0.12 - 0.36"),
        ("PDW", "14.1", "13.8", "-", "10.9", "fL", "9.8 - 16.1"),
        ("MPV", "11.0", "11.3", "10.6", "10.0", "fL", "7 - 12"),
        ("P-LCR", "33.4", "35.3", "-", "-", "%", "19.2 - 47")
    ],
    "Urinalysis (General)": [
        ("Color", "light yellow", "light yellow", "light yellow", "-", "", "-"),
        ("Transparency", "clear", "clear", "clear", "-", "", "clear"),
        ("Specific Gravity", "1.008", "1.015", "1.015", "-", "g/ml", "1.005 - 1.03"),
        ("pH", "5.5", "5.5", "6.0", "-", "", "5 - 8"),
        ("Protein", "not detected", "not detected", "not detected", "-", "mg/dL", "not detected"),
        ("Glucose", "not detected", "not detected", "not detected", "-", "mg/dL", "not detected"),
        ("Bilirubin", "not detected", "not detected", "not detected", "-", "", "not detected"),
        ("Urobilinogen", "normal", "normal", "normal", "-", "mg/dL", "normal"),
        ("Ketones", "not detected", "not detected", "not detected", "-", "mg/dL", "not detected"),
        ("Nitrites", "not detected", "not detected", "not detected", "-", "", "not detected"),
        ("Leukocytes (Strip)", "not detected", "not detected", "not detected", "-", "leu/uL", "not detected"),
        ("Erythrocytes (Strip)", "not detected", "not detected", "not detected", "-", "ery/uL", "not detected")
    ],
    "Urinalysis (Sediment)": [
        ("Squamous Epithelium", "-", "< 30.0", "rare", "-", "/uL", "< 30.0"),
        ("Transitional Epithelium", "-", "< 6.0", "rare", "-", "/uL", "< 6.0"),
        ("Renal Epithelium", "-", "< 1.0", "absent", "-", "/uL", "< 1.0"),
        ("Leukocytes", "-", "< 20.0", "0-8", "-", "/uL", "< 20.0"),
        ("Leukocyte Aggregates", "-", "absent", "-", "-", "", "absent"),
        ("Erythrocytes", "-", "< 20.0", "0-3", "-", "/uL", "< 20.0"),
        ("Hyaline Casts", "-", "< 2.0", "absent", "-", "/uL", "< 2.0"),
        ("Pathological Casts", "-", "absent", "absent", "-", "", "absent"),
        ("Crystals", "-", "absent", "few", "-", "", "absent"),
        ("Bacteria", "-", "< 30.0", "absent", "-", "/uL", "< 30.0"),
        ("Yeast", "-", "< 30.0", "absent", "-", "/uL", "< 30.0"),
        ("Sperm", "-", "< 10.0", "-", "-", "/uL", "< 10.0"),
        ("Mucus", "-", "< 10.0", "rare", "-", "/uL", "< 10.0")
    ],
    "Urine Chemistry": [
        ("Urine Creatinine", "59.1", "-", "-", "-", "mg/dL", "39.0 - 259.0"),
        ("Urine Cystine/Creatinine", "-", "-", "-", "-", "umol/g creatinine", "10 - 98"),
        ("Urine Albumin (Microalbuminuria)", "<3", "-", "-", "-", "mg/l", "< 20.0"),
        ("Urine Protein", "0.06", "-", "-", "-", "g/L", "< 0.15"),
        ("Urine Amylase", "98", "-", "-", "-", "U/L", "16 - 491"),
        ("Urine Potassium", "7.12", "-", "-", "-", "mmol/l", "20.00 - 80.00"),
        ("Urine Sodium", "15.5", "-", "-", "-", "mmol/l", "54.0 - 150.0"),
        ("Urine Urea", "2249", "-", "-", "-", "mg/dl", "1714 - 3565"),
        ("Urine Calcium", "11.3", "-", "-", "-", "mg/dl", "6.8 - 21.3"),
        ("Urine Magnesium", "7.1", "-", "-", "-", "mg/dl", "0.4 - 1.4"),
        ("Urine Phosphate", "26.40", "-", "-", "-", "mg/dl", "40.00 - 136.00"),
        ("Urine Chloride", "11", "-", "-", "-", "mmol/L", "46 - 168")
    ],
    "Urine Culture": [
        ("Urine Culture", "positive", "-", "-", "-", "Status", "negative"),
        ("Colony Count", "2 x 10^4", "-", "-", "-", "CFU/mL", "-"),
        ("Streptococcus agalactiae", "detected", "-", "-", "-", "Status", "not detected"),
        ("Penicillin", "susceptible", "-", "-", "-", "", "-"),
        ("Levofloxacin", "susceptible (increased exposure)", "-", "-", "-", "", "-"),
        ("Vancomycin", "susceptible", "-", "-", "-", "", "-"),
        ("Trimethoprim/Sulfamethoxazole", "susceptible", "-", "-", "-", "", "-"),
        ("Nitrofurantoin", "susceptible", "-", "-", "-", "", "-")
    ],
    "Metabolic Health": [
        ("Glucose", "86", "84", "89", "70", "mg/dl", "70 - 99"),
        ("HbA1c", "5.3", "5.18", "5.3", "-", "%", "4.8 - 5.9"),
        ("Insulin", "8.6", "11.2", "8.9", "-", "uU/mL", "2.6 - 24.9"),
        ("ALT", "18", "12", "14", "-", "U/L", "< 41"),
        ("AST", "33", "20", "25", "-", "U/L", "< 40"),
        ("GGTP", "18", "14", "18", "18", "U/L", "< 60"),
        ("Bilirubin Total", "0.61", "0.20", "0.39", "-", "mg/dL", "< 1.20"),
        ("Bilirubin Direct", "0.33", "-", "-", "-", "mg/dL", "< 0.3"),
        ("ALP", "76", "-", "89", "-", "U/L", "40 - 129"),
        ("LDH", "152", "123", "-", "-", "U/L", "< 250"),
        ("Albumin", "48.90", "-", "-", "-", "g/l", "35.00 - 52.00"),
        ("Creatinine", "0.96", "0.93", "0.93", "-", "mg/dl", "0.70 - 1.20"),
        ("Cystatin C", "0.80", "-", "-", "-", "mg/l", "0.51 - 1.05"),
        ("eGFR", "101.5", ">60", ">60", "-", "ml/min/1.73m^2", "> 60.0"),
        ("Uric Acid", "3.8", "3.2", "4.1", "-", "mg/dl", "3.4 - 7.0")
    ],
    "Cardiac Health & Coagulation": [
        ("Cholesterol LDL", "68", "76", "74", "75", "mg/dl", "< 115"),
        ("Cholesterol Non-HDL", "81", "96", "-", "-", "mg/dL", "< 130"),
        ("Cholesterol HDL", "38", "43", "35", "-", "mg/dL", "> 40"),
        ("Cholesterol Total", "118", "138", "119", "-", "mg/dL", "< 190"),
        ("Triglycerides", "57", "98", "48", "56", "mg/dL", "< 150"),
        ("Lipoprotein (a)", "7.16", "< 7.00", "-", "-", "nmol/l", "< 75"),
        ("ApoA1", "1.05", "-", "-", "-", "g/l", "1.10 - 2.05"),
        ("ApoB", "0.60", "-", "-", "-", "g/l", "< 1.0"),
        ("Homocysteine", "9.07", "6.74", "6.60", "6.50", "umol/l", "< 10"),
        ("NT-proBNP", "14.6", "22.9", "22.9", "< 10.0", "pg/ml", "< 125"),
        ("Creatine Kinase (CK)", "222", "153", "-", "-", "U/L", "20 - 200"),
        ("Myoglobin", "33.40", "24.30", "42.60", "-", "ng/ml", "28.00 - 72.00"),
        ("D-dimer", "-", "< 190", "< 190", "< 190", "ng/ml", "< 500"),
        ("Fibrinogen", "3.1", "-", "-", "-", "g/l", "2.0 - 4.0"),
        ("INR", "0.98", "0.94", "-", "-", "", "0.80 - 1.20"),
        ("APTT", "-", "31.6", "-", "-", "sec", "22.0 - 34.0"),
        ("PT", "12.4", "11.4", "-", "-", "sec", "10.0 - 15.0"),
        ("Prothrombin Index", "102", "-", "-", "-", "%", "80 - 120")
    ],
    "Micronutrients": [
        ("Vitamin D3", "46.0", "26.3", "52.5", "37.9", "ng/ml", "30 - 50"),
        ("Vitamin B12", "859", "562", "928", "-", "pg/ml", "197 - 771"),
        ("Ferritin", "42", "78", "134", "-", "ng/ml", "30 - 400"),
        ("Iron", "125", "41", "98", "-", "ug/dl", "59 - 150"),
        ("Transferrin", "3.00", "3.00", "-", "-", "g/l", "2.00 - 3.60"),
        ("Ceruloplasmin", "0.20", "-", "-", "-", "g/L", "0.15 - 0.30"),
        ("Folic Acid", "21.1", "8.5", "17.0", "-", "ng/ml", "3.9 - 26.8"),
        ("Magnesium", "2.07", "1.90", "2.13", "-", "mg/dl", "1.60 - 2.60"),
        ("Potassium", "4.0", "4.2", "3.8", "-", "mmol/l", "3.5 - 5.1"),
        ("Sodium", "139", "140", "-", "-", "mmol/l", "136 - 145"),
        ("Calcium (Total)", "9.58", "9.88", "9.88", "-", "mg/dL", "8.60 - 10.00"),
        ("Fosfor", "3.10", "4.83", "3.7", "-", "mg/dL", "2.5 - 4.5"),
        ("Iodine (Serum)", "72", "-", "-", "-", "ug/l", "40 - 80"),
        ("Selenium", "108.75", "-", "-", "-", "ug/l", "50 - 120"),
        ("Zinc", "16.93", "13.90", "22.07", "-", "umol/l", "9 - 18"),
        ("Copper (Serum)", "871.5", "-", "-", "-", "ug/l", "560 - 1110"),
        ("Vitamin B6", "101.5", "-", "58.6", "-", "ug/l", "5.7 - 55.1"),
        ("Vitamin B1", "54.2", "33.6", "69.1", "-", "ug/l", "33.1 - 60.7"),
        ("Vitamin A", "0.66", "0.47", "0.47", "-", "mg/l", "0.3 - 0.7"),
        ("Vitamin E", "11.4", "11.0", "9.5", "-", "mg/l", "5 - 20"),
        ("Vitamin C", "5.0", "4.6", "-", "-", "ug/ml", "4 - 15")
    ],
    "Immunology & Inflammation": [
        ("CRP (hs)", "0.611", "0.448", "< 0.15", "not detected", "mg/l", "< 5.0"),
        ("CRP (Conventional)", "-", "-", "-", "-", "mg/L", "< 5.0"),
        ("IL-6", "<1.5", "< 1.5", "1.6", "-", "pg/ml", "< 7.0"),
        ("Calprotectin (Circulating)", "1.33", "0.43", "0.41", "-", "ug/mL", "< 2.0"),
        ("Anti-TPO", "<9", "12.30", "-", "-", "IU/ml", "< 34.0"),
        ("Anti-TG", "16.80", "13.10", "-", "-", "IU/ml", "< 115.0"),
        ("ASO", "-", "209", "-", "-", "IU/mL", "< 200"),
        ("IgA (Serum)", "-", "-", "-", "-", "g/L", "0.7 - 4.0"),
        ("tTG IgA", "-", "-", "-", "-", "RU/ml", "< 20.0: negative; >= 20.0: positive"),
        ("DGP IgG", "-", "-", "-", "-", "RU/ml", "< 25: negative; >= 25: positive"),
        ("Exocrine Pancreatic Cell Antibodies IgG", "-", "-", "-", "-", "Status", "negative"),
        ("ASCA IgG", "-", "-", "-", "-", "Status", "negative"),
        ("Intestinal Goblet Cell Antibodies IgG", "-", "-", "-", "-", "Status", "negative"),
        ("Atypical ANCA (aANCA) IgG", "-", "-", "-", "-", "Status", "negative"),
        ("Rheumatoid Factor (RF)", "-", "-", "-", "-", "IU/mL", "< 14"),
        ("Anti-CCP", "-", "-", "-", "-", "U/mL", "< 17.00"),
        ("ANA IIFT", "-", "-", "-", "-", "Status", "negative"),
        ("TSH Receptor Antibodies (TRAb)", "-", "-", "-", "-", "IU/L", "< 0.550: negative; >= 0.550: positive"),
        ("Complement C3", "-", "-", "-", "-", "mg/dL", "90 - 180"),
        ("Complement C4", "-", "-", "-", "-", "mg/dL", "10.0 - 40.0")
    ],
    "Tumor Markers": [
        ("PSA Total", "0.15", "0.16", "0.195", "-", "ng/mL", "< 4.0"),
        ("PSA Free", "0.033", "-", "-", "-", "ng/mL", "-"),
        ("PSA Free/Total Ratio", "22.05", "-", "-", "-", "%", "> 25"),
        ("CEA", "3.0", "2.9", "2.2", "-", "ng/ml", "< 5.0"),
        ("AFP (ng/ml)", "1.99", "2.84", "-", "-", "ng/ml", "< 7.0"),
        ("AFP (IU/ml)", "-", "-", "2.0", "-", "IU/ml", "< 5.8"),
        ("HCG-Beta", "< 0.200", "< 0.200", "-", "-", "mIU/mL", "< 2.60"),
        ("CA 19-9", "4.6", "3.8", "5.5", "-", "U/ml", "< 34.0"),
        ("S-100", "0.10", "0.09", "0.05", "-", "ug/l", "< 0.15")
    ],
    "Infectious Diseases": [
        ("HIV", "Non-reactive", "Non-reactive", "Non-reactive", "Non-reactive", "Status", "Non-reactive"),
        ("Anti-HBs", "181.00", "221.00", "203.00", "-", "IU/l", "> 10"),
        ("HCV", "Non-reactive", "Non-reactive", "Non-reactive", "Non-reactive", "Status", "Non-reactive"),
        ("Syphilis (WR)", "Non-reactive", "Non-reactive", "Non-reactive", "-", "Status", "Non-reactive"),
        ("Chlamydia IgG", "< 5.0", "< 5.0", "< 5.0", "negative", "AU/ml", "< 9"),
        ("Chlamydia IgM", "2.0", "2.7", "2.7", "2.7", "NTU", "< 9"),
        ("HSV IgG", "1.19", "0.79", "1.35", "1.7", "Index", "< 0.9"),
        ("HSV IgM", "< 0.5", "< 0.5", "negative", "negative", "Index", "< 0.9"),
        ("SARS-CoV-2 RT-PCR", "-", "-", "-", "-", "Status", "negative")
    ],
    "Toxicology (Urine)": [
        ("Arsenic", "4.6", "11.8", "30.8", "-", "ug/l", "< 15.0"),
        ("Cadmium", "0.1", "0.1", "0.1", "-", "ug/l", "< 0.8"),
        ("Cobalt", "0.6", "-", "-", "-", "ug/l", "< 1.5"),
        ("Chromium", "0.1", "1.0", "0.2", "-", "ug/l", "< 0.6"),
        ("Nickel", "0.8", "0.5", "0.2", "-", "ug/l", "< 3.0"),
        ("Aluminum", "< 5.0", "-", "-", "-", "ug/l", "< 5.0"),
        ("Aluminum/Creatinine", "< 8.1", "-", "-", "-", "ug/g creatinine", "< 15"),
        ("Mercury", "< 1.0", "-", "-", "-", "ug/l", "< 1.0"),
        ("Mercury/Creatinine", "< 1.6", "-", "-", "-", "ug/g creatinine", "< 25"),
        ("Manganese", "< 1.0", "-", "-", "-", "ug/l", "< 1.5"),
        ("Copper", "2.34", "4.26", "3.15", "-", "ug/l", "2.0 - 80.0"),
        ("Lead", "0.2", "-", "-", "-", "ug/l", "< 20.0"),
        ("Lead/Creatinine", "0.3", "-", "-", "-", "ug/g creatinine", "< 25.0"),
        ("Glyphosate", "-", "< 0.60", "-", "-", "ng/ml", "< 1.40")
    ],
    "Stool Analysis": [
        ("Stool pH", "8.0", "-", "-", "-", "", "6.5 - 7.5"),
        ("Reducing Substances", "0.25", "-", "-", "-", "%", "< 0.25"),
        ("Starch Grains", "few in preparation", "-", "-", "-", "", "absent"),
        ("Fat Droplets", "single in preparation", "-", "-", "-", "", "absent"),
        ("Fatty Acid Crystals", "few in preparation", "-", "-", "-", "", "absent"),
        ("Muscle Fibers", "single in preparation", "-", "-", "-", "", "absent"),
        ("Mucus", "few in preparation", "-", "-", "-", "", "absent"),
        ("Leukocytes on Mucus", "present", "-", "-", "-", "", "absent"),
        ("Yeast Cells", "-", "-", "-", "-", "Status", "-"),
        ("Occult Blood (Human Hemoglobin)", "-", "-", "-", "-", "Status", "negative"),
        ("Parasites (Stool Ova)", "negative", "-", "-", "-", "Status", "negative"),
        ("Amoeba (Cysts/Trophozoites)", "not detected", "-", "-", "-", "Status", "not detected"),
        ("Helicobacter pylori Antigen", "0.12 (not detected)", "-", "-", "-", "Index", "< 0.9"),
        ("Giardia lamblia Antigen", "negative", "-", "-", "-", "Status", "negative"),
        ("Alpha-1 Antitrypsin (Stool)", "7.90", "-", "-", "-", "mg/dl", "< 27.50"),
        ("Calprotectin (Stool)", "291.70", "-", "-", "-", "ug/g", "< 50.00"),
        ("Lactoferrin (Stool)", "-", "-", "-", "-", "ug/ml", "0.00 - 7.20"),
        ("Pancreatic Elastase-1 (Stool)", "-", "-", "-", "-", "ug/g", ">= 200"),
        ("M2-PK (Stool)", "-", "-", "-", "-", "U/ml", "0.0 - 4.0"),
        ("Zonulin (Stool)", "-", "-", "-", "-", "uU/g", "< 60.1"),
        ("Butyric Acid (Stool)", "-", "-", "-", "-", "umol/g", "15.0 - 36.5"),
        ("Butyric Acid (Stool) %", "-", "-", "-", "-", "% of fatty acids", "15.0 - 23.0"),
        ("Stool Fat", "4.0", "-", "-", "-", "g/100g", "< 5.2"),
        ("Stool Water", "71.0", "-", "-", "-", "g/100g", "68.5 - 82.3"),
        ("Stool Protein", "1.5", "-", "-", "-", "g/100g", "< 1.5"),
        ("Stool Starch", "5.9", "-", "-", "-", "g/100g", "2.6 - 10.6"),
        ("Stool Sugar", "2.5", "-", "-", "-", "g/100g", "< 2.3"),
        ("Bile Acids (Stool)", "3.10", "-", "-", "-", "umol/g", "0.46 - 9.96"),
        ("Secretory sIgA (Stool)", "5023.4", "-", "-", "-", "ug/ml", "510.0 - 2040.0"),
        ("EPX (Stool)", "< 74.00", "-", "-", "-", "ng/ml", "< 357.60"),
        ("Beta-defensin (Stool)", "14.93", "-", "-", "-", "ng/ml", "8.00 - 60.00")
    ],
    MICROBIOTA_CATEGORY: microbiota_source_rows,
    "Stool Culture": [
        ("Salmonella species", "negative", "-", "-", "-", "Status", "negative"),
        ("Shigella species", "negative", "-", "-", "-", "Status", "negative"),
        ("Yersinia species", "negative", "-", "-", "-", "Status", "negative"),
        ("Aeromonas species", "negative", "-", "-", "-", "Status", "negative"),
        ("Plesiomonas species", "negative", "-", "-", "-", "Status", "negative")
    ],
    "Stool Pathogen PCR": [],
    "Proteinogram": [
        ("Total Protein", "-", "-", "-", "-", "g/L", "64.0 - 83.0"),
        ("Albumin", "-", "62.3", "-", "-", "%", "55.8 - 66.1"),
        ("Alpha-1 Globulin", "-", "2.9", "-", "-", "%", "2.9 - 4.9"),
        ("Alpha-2 Globulin", "-", "7.0", "-", "-", "%", "7.1 - 11.8"),
        ("Beta-1 Globulin", "-", "5.9", "-", "-", "%", "4.7 - 7.2"),
        ("Beta-2 Globulin", "-", "4.9", "-", "-", "%", "3.2 - 6.5"),
        ("Gamma Globulin", "-", "17.0", "-", "-", "%", "11.1 - 18.8"),
        ("Albumin (Concentration)", "-", "-", "-", "-", "g/L", "40.2 - 47.6"),
        ("Alpha-1 Globulin (Concentration)", "-", "-", "-", "-", "g/L", "2.1 - 3.5"),
        ("Alpha-2 Globulin (Concentration)", "-", "-", "-", "-", "g/L", "5.1 - 8.5"),
        ("Beta-1 Globulin (Concentration)", "-", "-", "-", "-", "g/L", "3.4 - 5.2"),
        ("Beta-2 Globulin (Concentration)", "-", "-", "-", "-", "g/L", "2.3 - 4.7"),
        ("Gamma Globulin (Concentration)", "-", "-", "-", "-", "g/L", "8.0 - 13.5")
    ],
    "Hormonal Panel": [
        ("Testosterone (Total)", "32.10", "27.50", "28.60", "28.70", "nmol/l", "8.64 - 29.00"),
        ("Testosterone (Free)", "-", "-", "19.17", "-", "pg/ml", "9.10 - 32.20"),
        ("DHT", "762.3", "-", "-", "-", "pg/ml", "250 - 990"),
        ("Estradiol (E2)", "213", "141", "188", "176", "pmol/l", "41 - 159"),
        ("Prolactin", "14.90", "24.00", "9.64", "22.70", "ng/mL", "4.04 - 15.20"),
        ("Cortisol", "17.4", "17.4", "17.1", "-", "ug/dl", "4.8 - 19.5"),
        ("TSH", "4.57", "3.17", "1.68", "3.54", "mIU/L", "0.27 - 4.20"),
        ("Free T3 (FT3)", "5.47", "4.54", "4.29", "5.57", "pmol/L", "3.10 - 6.80"),
        ("Free T4 (FT4)", "19.80", "16.30", "20.67", "17.70", "pmol/L", "11.90 - 21.60"),
        ("LH", "7.39", "10.20", "4.46", "-", "mIU/mL", "1.70 - 8.60"),
        ("FSH", "2.1", "3.0", "1.6", "3.0", "mIU/mL", "1.5 - 12.4"),
        ("SHBG", "54.7", "43.2", "35.0", "34.3", "nmol/L", "18.3 - 54.1"),
        ("DHEA-SO4", "92.9", "97.7", "124.0", "111.0", "ug/dl", "88.9 - 427"),
        ("Progesterone", "0.842", "1.390", "1.370", "-", "nmol/l", "< 0.474"),
        ("17-OH Progesterone", "-", "-", "1.59", "2.31", "ng/ml", "0.37 - 2.87"),
        ("17-Hydroxypregnenolone", "5.30", "-", "-", "-", "ug/l", "0.90 - 11.70"),
        ("IGF-1", "158", "229", "201", "-", "ng/ml", "61 - 271")
    ]
}

# Dated laboratory specimens, not monthly averages. Full transcription, original
# units/ranges/flags, methods and pending assays: results/Labs-2026-09-16/Sources.md.
# September 17 PDFs complete the proteinogram and confirm the portal stool
# results, including their September 16 collection date and elastase range.
# September 18 immunoblot completes 16 qualitative antibody results.
# September 23-24 reports complete stool sIgA, M2-PK, ANA IIFT, tTG IgA and DGP IgG.
# September 25 report completes serum selenium from the September 16 specimen.
# September 29 reports complete stool zonulin and both butyric acid measurements.
# The September 29 Diagnostyka report adds lactoferrin and confirms M2-PK.
# October 26 and November 3 reports complete four serum IgG/IIF antibodies and
# urine cystine/creatinine plus urine creatinine from the September 16 specimens.
# Their issue/download dates do not create new November observations.
lab_followups = {
    "2026-09": {
        "Morphology": {
            "Hemoglobin": "15.30", "Hematocrit": "45.7", "Erythrocytes": "5.3",
            "MCV": "86.6", "MCH": "29.0", "MCHC": "33.5", "RDW-CV": "13.2",
            "RDW-SD": "41.9", "Leukocytes": "7.0", "Neutrophils": "1.9",
            "Neutrophils %": "26.40", "Lymphocytes": "3.4", "Lymphocytes %": "47.9",
            "Monocytes": "0.7", "Monocytes %": "9.5", "Eosinophils": "1.1",
            "Eosinophils %": "15.5", "Basophils": "0.0", "Basophils %": "0.6",
            "Immature Granulocytes": "0.0", "Immature Granulocytes %": "0.1",
            "Platelets": "255.0", "PCT": "0.27", "PDW": "13.5", "MPV": "10.7",
            "P-LCR": "30.8",
        },
        "Urinalysis (General)": {
            "Color": "light yellow", "Transparency": "clear", "Specific Gravity": "1.008",
            "pH": "6.5", "Protein": "not detected", "Glucose": "not detected",
            "Bilirubin": "not detected", "Urobilinogen": "normal", "Ketones": "not detected",
            "Nitrites": "not detected", "Leukocytes (Strip)": "not detected",
            "Erythrocytes (Strip)": "not detected",
        },
        "Urine Culture": {"Urine Culture": "pending"},
        "Urine Chemistry": {"Urine Creatinine": "29.0", "Urine Cystine/Creatinine": "43"},
        "Metabolic Health": {"Uric Acid": "3.0", "LDH": "130"},
        "Cardiac Health & Coagulation": {"Creatine Kinase (CK)": "118"},
        "Micronutrients": {"Selenium": "90.60"},
        "Immunology & Inflammation": {
            "CRP (Conventional)": "0.7", "IgA (Serum)": "3.0", "ASO": "390",
            "Rheumatoid Factor (RF)": "< 10", "Anti-CCP": "<8", "Anti-TG": "18.90",
            "Anti-TPO": "<9", "TSH Receptor Antibodies (TRAb)": "< 0.14",
            "Complement C3": "89", "Complement C4": "14.2",
            "ANA IIFT": "negative at 1:80",
            "tTG IgA": "< 2.00", "DGP IgG": "< 2.0",
            "Exocrine Pancreatic Cell Antibodies IgG": "negative", "ASCA IgG": "negative",
            "Intestinal Goblet Cell Antibodies IgG": "negative", "Atypical ANCA (aANCA) IgG": "negative",
        },
        "Stool Analysis": {
            "Stool pH": "8.0", "Reducing Substances": "0.00",
            "Starch Grains": "fairly numerous in preparation",
            "Fat Droplets": "absent in preparation", "Fatty Acid Crystals": "single in preparation",
            "Muscle Fibers": "single in preparation", "Mucus": "single in preparation",
            "Yeast Cells": "present", "Occult Blood (Human Hemoglobin)": "negative",
            "Calprotectin (Stool)": "< 5.0", "Pancreatic Elastase-1 (Stool)": "600.0",
            "Secretory sIgA (Stool)": "339.8",
            "M2-PK (Stool)": "< 1.00",
            "Lactoferrin (Stool)": "< 0.10",
            "Zonulin (Stool)": "217.0",
            "Butyric Acid (Stool)": "14.4", "Butyric Acid (Stool) %": "14.8",
        },
        "Stool Pathogen PCR": {
            "Adenovirus F 40/41": "not detected",
            "Astrovirus": "not detected",
            "Norovirus GI/GII": "not detected",
            "Rotavirus A": "not detected",
            "Sapovirus (I, II, IV, V)": "not detected",
            "Campylobacter (jejuni, coli, upsaliensis)": "not detected",
            "Clostridioides difficile (Toxin A/B)": "not detected",
            "Plesiomonas shigelloides": "not detected",
            "Salmonella": "not detected",
            "Vibrio (parahaemolyticus, vulnificus, cholerae)": "not detected",
            "Vibrio cholerae": "not detected",
            "Yersinia enterocolitica": "not detected",
            "Enteroaggregative E. coli (EAEC)": "not detected",
            "Enteropathogenic E. coli (EPEC)": "detected",
            "Enterotoxigenic E. coli (ETEC) lt/st": "not detected",
            "Shiga-like Toxin-producing E. coli (STEC) stx1/stx2": "not detected",
            "Shigella/Enteroinvasive E. coli (EIEC)": "not detected",
            "Cryptosporidium": "not detected",
            "Cyclospora cayetanensis": "not detected",
            "Entamoeba histolytica": "not detected",
            "Giardia lamblia": "not detected",
        },
        "Proteinogram": {
            "Total Protein": "74.90", "Albumin": "60.1", "Alpha-1 Globulin": "3.5",
            "Alpha-2 Globulin": "7.6", "Beta-1 Globulin": "6.4", "Beta-2 Globulin": "4.6",
            "Gamma Globulin": "17.8", "Albumin (Concentration)": "45.0",
            "Alpha-1 Globulin (Concentration)": "2.6", "Alpha-2 Globulin (Concentration)": "5.7",
            "Beta-1 Globulin (Concentration)": "4.8", "Beta-2 Globulin (Concentration)": "3.4",
            "Gamma Globulin (Concentration)": "13.3",
        },
        "Hormonal Panel": {"TSH": "4.25", "Free T3 (FT3)": "5.66", "Free T4 (FT4)": "19.70"},
    },
}
for name in lab_followups["2026-09"]["Stool Pathogen PCR"]:
    data["Stool Pathogen PCR"].append(
        (name, *("-" for _ in historical_date_columns), "Status", "-")
    )
    no_score_markers.add(("Stool Pathogen PCR", name))
no_score_markers.add(("Stool Analysis", "Yeast Cells"))
no_score_markers.add(("Immunology & Inflammation", "ANA IIFT"))
for name in (
    "Exocrine Pancreatic Cell Antibodies IgG", "ASCA IgG",
    "Intestinal Goblet Cell Antibodies IgG", "Atypical ANCA (aANCA) IgG",
):
    no_score_markers.add(("Immunology & Inflammation", name))

# ANA/ENA source '-' means negative; it must not become a missing report cell.
for name in ANA_ENA_MARKERS:
    data["Immunology & Inflammation"].append(
        (name, *("-" for _ in historical_date_columns), "Status", "negative")
    )
    lab_followups["2026-09"]["Immunology & Inflammation"][name] = (
        "equivocal (+)" if name == "Centromere B" else "negative"
    )
    no_score_markers.add(("Immunology & Inflammation", name))

# Three original tests remain without supplied results after the November 3
# reports. All completed assays have result rows.
# An assay disappearing from a waiting list is not a completed result.
# Assays without a completed result do not acquire guessed units or references.
lab_pending_tests = {
    "Stool Analysis": ["Histamine"],
    "Urine Chemistry": ["Iodine in 24-hour urine"],
    "Urine Culture": ["Urine culture"],
}

# Oura calendar means and dated Withings/app observations, reviewed 2026-09-06.
# Full provenance and aggregation windows: results/Vitals-2026-09-06/Sources.md.
vitals_followups = {
    "2026-09": {
        "Blood Pressure": "108/76",
        "Nighttime BP Pattern": "typical dipping",
        "Average Sleeping HR (Oura)": "65.9",
        "Mean Nightly Lowest HR (Oura)": "59.0",
        "ECG Rhythm": "normal sinus rhythm",
        "Heart Sounds": "inconclusive",
        "PWV": "6.1",
        "VO2max": "44",
        "Cardiovascular Age Difference (Oura)": "-6.5",
        "Respiratory Rate (Sleep)": "12.4",
        "Body Mass": "80.4",
        "BMI": "24.8",
        "Body Fat": "13.6",
        "Muscle": "82.3",
        "Bone": "4.2",
        "Visceral Fat Index": "2.3",
        "Sleep Apnea AHI": "0",
        "Nerve Health Score": "pending",
        "Max HRV": "51",
        "Average HRV (Sleep)": "24.6",
        "Sleep Duration": "7.51",
        "Time in Bed": "8.86",
        "Sleep Efficiency": "84.8",
        "Sleep Latency": "15.0",
        "Sleep Score": "81.6",
        "REM Sleep": "1.64",
        "Deep Sleep": "1.14",
        "Stress": "low",
    },
    "2026-08": {
        "Blood Pressure": "105/71",
        "Average Sleeping HR (Oura)": "66.2",
        "Mean Nightly Lowest HR (Oura)": "58.8",
        "ECG Rhythm": "normal sinus rhythm",
        "Heart Sounds": "normal (apex area)",
        "PWV": "6.5",
        "Respiratory Rate (Sleep)": "12.3",
        "Body Mass": "80.3",
        "BMI": "24.8",
        "Body Fat": "15.2",
        "Muscle": "80.7",
        "Bone": "4.1",
        "Visceral Fat Index": "2.4",
        "Nerve Health Score": "69",
        "Average HRV (Sleep)": "25.8",
        "Sleep Duration": "7.60",
        "Time in Bed": "9.00",
        "Sleep Efficiency": "84.6",
        "Sleep Latency": "22.7",
        "Sleep Score": "78.7",
        "REM Sleep": "1.72",
        "Deep Sleep": "1.05",
    },
}

# Manual sizes reported on September 6; these are snapshots, not device means.
# The user confirmed a height of 180cm.
body_measurements_2026_09 = {
    "Height": "180",
    "Waist Circumference (Narrowest Point)": "85",
    "Hip Circumference": "99",
    "Chest Circumference": "106",
    "Shoulder Circumference": "117.5",
    "Neck Circumference": "38.5",
    "Right Upper Arm Circumference (Flexed)": "38",
    "Right Forearm Circumference": "32",
    "Right Wrist Circumference": "15.5",
    "Right Thigh Circumference": "60",
    "Right Calf Circumference": "36",
    "Right Ankle Circumference": "24",
    "Right Above-Ankle Circumference": "21",
    "Right Foot Length": "25.5",
    "Head Circumference": "57",
}
# November review confirms the narrowest waist and flexed upper-arm measurements.
body_measurements_2026_11 = {
    "Waist Circumference (Narrowest Point)": "80.5",
    "Chest Circumference": "105",
    "Neck Circumference": "38.5",
    "Head Circumference": "57",
    "Upper Facial Third Length": "6",
    "Middle Facial Third Length": "6",
    "Lower Facial Third Length": "6",
    "Hip Circumference": "96",
    "Right Thigh Circumference": "59",
    "Left Thigh Circumference": "58.5",
    "Right Upper Arm Circumference (Flexed)": "37",
    "Left Upper Arm Circumference (Flexed)": "37",
    "Right Forearm Circumference": "31.5",
    "Left Forearm Circumference": "30.5",
    "Shoulder Circumference": "120",
    "Right Calf Circumference": "36",
    "Left Calf Circumference": "35.5",
}
# Retain the last known sizes where the user supplied no November update.
body_measurements_2026_11_carried_forward = {
    name: value for name, value in body_measurements_2026_09.items()
    if name not in body_measurements_2026_11
}
# User-confirmed progress for this comparison; not a clinical waist target.
body_measurement_goal_comparisons = {
    "Waist Circumference (Narrowest Point)": ("2026-11", "2026-09"),
}
existing_manual_markers = {row[0] for row in data["Vitals & Functional Health"]}
for name in body_measurements_2026_09 | body_measurements_2026_11:
    if name not in existing_manual_markers:
        data["Vitals & Functional Health"].append(
            (name, *("-" for _ in historical_date_columns), "cm", "-")
        )
    no_score_markers.add(("Vitals & Functional Health", name))
vitals_followups["2026-09"].update(body_measurements_2026_09)
vitals_followups.setdefault("2026-11", {}).update(
    body_measurements_2026_11_carried_forward | body_measurements_2026_11
)

vitals_markers = {row[0] for row in data["Vitals & Functional Health"]}
for followup_date, measurements in vitals_followups.items():
    if followup_date not in followup_date_columns or measurements.keys() - vitals_markers:
        raise ValueError(f"Unknown date or vitals marker in follow-up: {followup_date}")

result_notes = {
    MICROBIOTA_CATEGORY: [
        {
            "text": "ALAB FloraGen, GA-map Dysbiosis Test Lx v2. One stool specimen collected July 7, 2026, received July 9, and reported August 4; values therefore appear under July, not the issue month. Source: <a href='results/6399110771-sig.pdf'>original laboratory PDF</a>; <a href='results/Gut-Microbiota-2026-07-07/Sources.md'>transcription and method notes</a>.",
            "markers": [],
        },
        {
            "text": "The dysbiosis index of 3 is classified by this lab as mild dysbiosis; bacterial diversity is reported as expected, with no numerical Shannon index supplied. Group assessments reproduce the laboratory's classifications. These results are separate from the stool calprotectin and sIgA measurements; group names do not establish inflammation, infection, intestinal permeability or actual short-chain fatty acid production.",
            "markers": [],
        },
        {
            "text": "Marker values transcribe the plotted positions on the lab's -3 to +3 relative-abundance chart. The unnumbered central reference column is encoded as 0; negative/positive values lie to its left/right. These are ordered chart positions; the PDF supplies no percentages, absolute counts, fold changes or standard-deviation units. A nonzero position is not automatically an abnormal group assessment. Dots follow each marker's laboratory color band; dark green is reference, light green is a small association with increased dysbiosis index, orange moderate and red high. Both greens use a green dot; † identifies the small-association band. These are not therapeutic targets or the general report's health-severity scores. Broad marker names can cover several taxa and do not prove that a named pathogen or toxigenic strain is present.",
            "markers": [],
        },
    ],
    "Vitals & Functional Health": [
        {
            "text": "July 2026 onward uses imported monthly means wherever supported measurements are available. Dated manual observations and original estimates remain where no imported replacement exists, distinguished by their source notes; a dash means no measurement. Original observations are preserved in the source history: <a href='results/Vitals-2026-09-06/Sources.md'>vitals source record</a>. Additional provider-specific measurements and classification counts appear when supplied by the APIs; no clinical targets are invented for them.",
            "markers": [],
        },
        {
            "text": "The original August and September body-composition snapshots are dated August 28 and September 5. Bone is the Withings estimate as a percentage of body weight. Visceral fat uses the <a href='https://support.withings.com/hc/en-us/articles/11003948038545-Body-Scan-Learn-more-about-Visceral-Fat-Index'>Withings 0–20 index</a>. Muscle percentage is distinct from lean mass.",
            "markers": [
                {"rows": ["Body Mass", "Body Fat", "Muscle"], "target": "value", "dates": ["2026-09", "2026-08", "2026-07"]},
                {"rows": ["Bone", "Visceral Fat Index"], "target": "value", "dates": ["2026-09", "2026-08"]},
            ],
        },
        {
            "text": "Oura sleep, respiratory rate, nightly HR and HRV values are arithmetic means of 31 nights in August and 5 nights on September 1-5; the empty September 6 export row is excluded. Mean nightly lowest HR averages each night's minimum, while average sleeping HR averages nightly mean HR. These are kept separate from the original resting/sleeping HR estimates. Sleep durations are decimal hours, rounded to two places.",
            "markers": [
                {"rows": ["Average Sleeping HR (Oura)", "Mean Nightly Lowest HR (Oura)", "Average HRV (Sleep)", "Respiratory Rate (Sleep)", "Sleep Duration", "Time in Bed", "Sleep Efficiency", "Sleep Latency", "Sleep Score", "REM Sleep", "Deep Sleep"], "target": "value", "dates": ["2026-09", "2026-08"]},
            ],
        },
        {
            "text": "Original Withings snapshots: August BP and normal apex heart sounds are from August 26; August PWV and ECG are from August 28. September BP, PWV, ECG and heart sounds are from September 5; imported replacements have a separate source note. The September heart-sound recording is inconclusive, so no directional trend is assigned across it. Heart-sound and ECG entries are device classifications.",
            "markers": [
                {"rows": ["Blood Pressure", "PWV", "ECG Rhythm", "Heart Sounds"], "target": "value", "dates": ["2026-09", "2026-08"]},
            ],
        },
        {
            "text": "Original AHI snapshot: 0 on September 2; imported AHI means have a separate source note. Nerve health 69 is the confirmed August score; September is pending. Max HRV 51ms is the maximum shown for September 3, not a monthly maximum; it uses a different window from average nighttime HRV.",
            "markers": [
                {"row": "Sleep Apnea AHI", "target": "value", "dates": ["2026-09"]},
                {"rows": ["Max HRV", "Nerve Health Score"], "target": "value", "dates": ["2026-09", "2026-07"]},
                {"row": "Nerve Health Score", "target": "value", "dates": ["2026-08"]},
                {"row": "Maximum Heart Rate", "target": "value", "dates": ["2026-07"]},
            ],
        },
        {
            "text": "Oura overview captured September 6: current-month VO2max 44; cardiovascular age 6.5 years younger; cumulative stress low. Typical nighttime dipping describes the last 30 days and supplies no dip percentage. The app's typical sleep score of 81 has an unspecified window; the table uses imported calendar means.",
            "markers": [
                {"rows": ["VO2max", "Cardiovascular Age Difference (Oura)", "Stress", "Nighttime BP Pattern"], "target": "value", "dates": ["2026-09"]},
            ],
        },
    ],
    "Urinalysis (General)": [
        {
            "text": "Low specific gravity may reflect high hydration; interpret alongside the otherwise clean urinalysis and kidney markers.",
            "markers": [
                {"row": "Specific Gravity", "target": "trend"},
            ],
        },
    ],
    "Morphology": [
        {
            "text": "Eosinophils rose from 0.5 to 1.1 x 10^9/L and from 7.7% to 15.5% since July. Both September results are high; the cause remains under investigation.",
            "markers": [
                {"rows": ["Eosinophils", "Eosinophils %"], "target": "value", "dates": ["2026-09", "2026-07", "2026-01", "2025-05", "2025-01"]},
                {"rows": ["Eosinophils %"], "target": "trend"},
            ],
        },
    ],
    "Urine Chemistry": [
        {
            "text": "Spot urine electrolytes vary with hydration, intake and supplements. Interpret the low electrolytes and high magnesium alongside the reassuring serum electrolytes and kidney markers.",
            "markers": [
                {"rows": ["Urine Potassium", "Urine Sodium", "Urine Magnesium", "Urine Phosphate", "Urine Chloride"], "target": "value", "dates": ["2026-07"]},
            ],
        },
        {
            "text": "<a href='results/Labs-2026-09-16/Sources.md#urine-cystine-and-creatinine-issued-2026-11-03'>Limbach, 2026-09-16</a>.",
            "markers": [
                {"rows": ["Urine Creatinine", "Urine Cystine/Creatinine"], "target": "value", "dates": ["2026-09"]},
            ],
        },
    ],
    "Urine Culture": [
        {
            "text": "Low-count Streptococcus agalactiae growth without symptoms and with a clean urinalysis may reflect contamination or colonization. Repeat a clean-catch culture if clarification is needed.",
            "markers": [
                {"rows": ["Urine Culture", "Colony Count", "Streptococcus agalactiae"], "target": "value", "dates": ["2026-07"]},
            ],
        },
        {
            "text": "Levofloxacin susceptibility requires increased exposure. Nitrofurantoin susceptibility applies only to uncomplicated UTI and does not extend to other nitrofurans.",
            "markers": [
                {"rows": ["Levofloxacin", "Nitrofurantoin"], "target": "value", "dates": ["2026-07"]},
            ],
        },
    ],
    "Metabolic Health": [
        {
            "text": "Liver enzymes remain within range, but trends are interpreted in the context of isotretinoin plus Fo-Ti. Fo-Ti is being discontinued because Polygonum multiflorum has documented liver-injury risk and little upside.",
            "markers": [
                {"rows": ["ALT", "AST", "Bilirubin Total"], "target": "trend"},
                {"row": "Bilirubin Direct", "target": "value", "dates": ["2026-07"]},
            ],
        },
    ],
    "Cardiac Health & Coagulation": [
        {
            "text": "Mildly low HDL sits alongside favorable ApoB, LDL, triglycerides and inflammation markers. Focus on overall cardiovascular risk rather than raising HDL alone.",
            "markers": [
                {"row": "Cholesterol HDL", "target": "value", "dates": ["2026-07"]},
            ],
        },
        {
            "text": "CK fell from 222 to 118U/L, back within range after July's intensive training block.",
            "markers": [
                {"row": "Creatine Kinase (CK)", "target": "trend"},
                {"row": "Creatine Kinase (CK)", "target": "value", "dates": ["2026-09", "2026-07"]},
            ],
        },
    ],
    "Micronutrients": [
        {
            "text": "Vitamin B12 went above range, likely from supplementation. B12 toxicity is generally low, but the plan is to lower the supplementation dose.",
            "markers": [
                {"row": "Vitamin B12", "target": "trend"},
                {"row": "Vitamin B12", "target": "value", "dates": ["2026-07", "2025-05"]},
            ],
        },
    ],
    "Immunology & Inflammation": [
        {
            "text": "Centromere B is equivocal (+); the other 15 immunoblot antibodies are negative.",
            "markers": [
                {"row": "Centromere B", "target": "value", "dates": ["2026-09"]},
            ],
        },
        {
            "text": "<a href='results/Labs-2026-09-16/Sources.md#intestinal-igg-antibodies-issued-2026-10-26'>Intestinal IgG (IIF), 2026-09-16</a>.",
            "markers": [
                {"rows": ["Exocrine Pancreatic Cell Antibodies IgG", "ASCA IgG", "Intestinal Goblet Cell Antibodies IgG", "Atypical ANCA (aANCA) IgG"], "target": "value", "dates": ["2026-09"]},
            ],
        },
    ],
    "Toxicology (Urine)": [
        {
            "text": "The 2025-05 arsenic elevation was likely due to high salmon consumption.",
            "markers": [
                {"row": "Arsenic", "target": "trend"},
                {"row": "Arsenic", "target": "value", "dates": ["2025-05"]},
            ],
        },
    ],
    "Stool Analysis": [
        {
            "text": "Calprotectin fell from 291.70 to &lt;5.0ug/g, within the lab's normal range. Stool sIgA fell from 5023.4 to 339.8ug/ml, now below the 510-2040 reference range.",
            "markers": [
                {"rows": ["Calprotectin (Stool)", "Secretory sIgA (Stool)"], "target": "value", "dates": ["2026-09", "2026-07"]},
            ],
        },
    ],
    "Stool Pathogen PCR": [
        {
            "text": "EPEC was detected by PCR; the earlier negative stool culture tested different organisms.",
            "markers": [
                {"row": "Enteropathogenic E. coli (EPEC)", "target": "value", "dates": ["2026-09"]},
            ],
        },
    ],
    "Proteinogram": [
        {
            "text": "Protein fractions are within range. The lab notes a double alpha-2 fraction, with no hemolysis.",
            "markers": [
                {"rows": ["Alpha-2 Globulin", "Alpha-2 Globulin (Concentration)"], "target": "value", "dates": ["2026-09"]},
            ],
        },
    ],
    "Tumor Markers": [
        {
            "text": "Total PSA is low at 0.15ng/mL. Free PSA has no standalone reference range; the free/total ratio adds little information at this total PSA level.",
            "markers": [
                {"rows": ["PSA Total", "PSA Free", "PSA Free/Total Ratio"], "target": "value", "dates": ["2026-07"]},
            ],
        },
    ],
    "Hormonal Panel": [
        {
            "text": "Elevated estradiol may partly reflect high testosterone and body fat. Recheck with a sensitive E2 method and interpret with symptoms before considering suppression.",
            "markers": [
                {"row": "Estradiol (E2)", "target": "trend"},
                {"row": "Estradiol (E2)", "target": "value", "dates": ["2026-07", "2025-05", "2025-01"]},
            ],
        },
        {
            "text": "Prior prolactin elevations were likely due to high sexual activity before testing.",
            "markers": [
                {"row": "Prolactin", "target": "value", "dates": ["2026-01", "2025-01"]},
            ],
        },
        {
            "text": "TSH remains slightly high at 4.25mIU/L, with FT3 and FT4 within range. July testing had biotin and preparation caveats; September washout is unknown.",
            "markers": [
                {"rows": ["TSH", "Free T4 (FT4)"], "target": "trend"},
                {"rows": ["TSH", "Free T3 (FT3)", "Free T4 (FT4)"], "target": "value", "dates": ["2026-09", "2026-07"]},
            ],
        },
        {
            "text": "Progesterone remains elevated because of ongoing daily 0.5 mg dutasteride use.",
            "markers": [
                {"row": "Progesterone", "target": "value", "dates": ["2026-07", "2026-01", "2025-05"]},
            ],
        },
    ],
}

# Separate rows for methods, specimen types or units that cannot be pooled.
# The shared comparison scale for existing rows is unchanged.
additional_lab_rows = {
    "Morphology": [
        ("Platelet Morphology", "Status", "-"),
        ("Erythrocyte Morphology", "Status", "-"),
        ("Leukocyte Morphology", "Status", "-"),
        ("Metamyelocytes", "%", "-"),
        ("Band Neutrophils", "%", "1 - 5"),
        ("Segmented Neutrophils", "%", "45 - 70"),
        ("Lymphocytes (Manual)", "%", "20 - 45"),
        ("Monocytes (Manual)", "%", "3 - 8"),
        ("Eosinophils (Manual)", "%", "1 - 5"),
        ("Reactive Lymphocytes", "%", "-"),
        ("Granular Lymphocytes", "%", "-"),
        ("ABO Group", "Status", "-"),
        ("Rh D", "Status", "-"),
        ("Red Cell Antibody Screen", "Status", "-"),
        ("Confirmation (POTW)", "Status", "-"),
    ],
    "Metabolic Health": [
        ("eGFR (MDRD)", "", "> 60"),
        ("Urea", "mg/dL", "19 - 44"),
        ("Amylase", "U/L", "23 - 96"),
    ],
    "Cardiac Health & Coagulation": [("D-dimer (FEU)", "ng/ml FEU", "< 500")],
    "Micronutrients": [("Chloride", "mmol/l", "98 - 107")],
    "Immunology & Inflammation": [
        ("ESR", "mm/h", "<= 15"),
        ("Waaler-Rose", "IU/mL", "< 8"),
        ("IgE (Total)", "IU/mL", "< 100"),
        *((name, "kU/l", "Class 0 < 0.35") for name in POLYCHECK_MARKERS),
    ],
    "Infectious Diseases": [
        ("HBsAg", "Status", "negative"),
        ("Syphilis (WR Index)", "S/CO", "< 1 non-reactive"),
        ("Malaria Rapid Test", "Status", "negative"),
        ("Malaria Microscopy", "Status", "negative"),
    ],
    "Stool Analysis": [
        ("C. difficile Toxin A", "Status", "negative"),
        ("C. difficile Toxin B", "Status", "negative"),
    ],
}
for category, rows in additional_lab_rows.items():
    for name, unit, reference in rows:
        data[category].append((name, *("-" for _ in historical_date_columns), unit, reference))

for result in HISTORICAL_LABS:
    category, marker, date = result["category"], result["marker"], result["date"]
    row = next(row for row in data[category] if row[0] == marker)
    if row[-2] != result["unit"]:
        raise ValueError(f"Historical result unit mismatch: {category} / {marker}")
    observations = lab_followups.setdefault(date, {}).setdefault(category, {})
    if marker in observations:
        raise ValueError(f"Duplicate historical result: {date} / {category} / {marker}")
    observations[marker] = result["value"]
no_score_markers.add(("Infectious Diseases", "SARS-CoV-2 RT-PCR"))

for category in {result["category"] for result in HISTORICAL_LABS}:
    dated_results = [result for result in HISTORICAL_LABS if result["category"] == category]
    alab = [result for result in dated_results if result.get("source") == "ALAB"]
    dated_results = [result for result in dated_results if result.get("source") != "ALAB"]
    for date in sorted({result["date"] for result in dated_results}, reverse=True):
        panel = [result for result in dated_results if result["date"] == date]
        markers = [result["marker"] for result in panel]
        calculated = {result["marker"] for result in panel if result.get("calculated")}
        detail = ""
        if calculated == {"Cholesterol LDL", "Cholesterol Non-HDL"}:
            detail = " LDL and non-HDL are calculated."
        elif calculated:
            detail = f" Calculated: {', '.join(sorted(calculated))}."
        result_notes.setdefault(category, []).append({
            "text": f"{date}: <a href='{HISTORICAL_LABS_SOURCE}'>source reports and original ranges</a>.{detail}",
            "placement": "date_header",
            "markers": [{"rows": markers, "target": "value", "dates": [date]}],
        })

    if alab:
        # One shared note across the ALAB columns in each section.
        dates = sorted({result["date"] for result in alab}, reverse=True)
        detail = {
            "Metabolic Health": " Fasting status is unknown. The report gives no unit for MDRD.",
            "Hormonal Panel": " Both historical cortisol samples fall outside the printed time windows.",
        }.get(category, "")
        calculated_ldl = sorted(r["date"] for r in alab if r["marker"] == "Cholesterol LDL" and r["calculated"])
        if calculated_ldl:
            detail += " The lab calculated LDL on " + " and ".join(calculated_ldl) + "."
        result_notes.setdefault(category, []).append({
            "text": f"<a href='{HISTORICAL_LABS_SOURCE}#alab'>ALAB results, original ranges and flags</a>.{detail}",
            "placement": "date_header",
            "markers": [
                {"rows": [r["marker"] for r in alab if r["date"] == date], "target": "value", "dates": [date]}
                for date in dates
            ],
        })

# Keep qualifications beside the affected results, separate from the shared source.
for category, marker, date, detail in (
    ("Cardiac Health & Coagulation", "D-dimer (FEU)", "2019-10-07",
     "Page 13 shows 190 in the result column and &lt;190ng/ml FEU beside it. This entry is unscored."),
    ("Immunology & Inflammation", "D. farinae (d02)", "2022-05-20",
     "ALAB marked 0.27kU/l ↑ even though the printed class 0 range is &lt;0.35kU/l."),
    ("Morphology", "Granular Lymphocytes", "2019-09-24",
     "ALAB marked granular lymphocytes ↑ without printing a reference interval."),
    ("Infectious Diseases", "Malaria Microscopy", "2019-09-21",
     "No Plasmodium seen. The lab reported reduced diagnostic quality because the thick film was very thin."),
):
    if marker in lab_followups.get(date, {}).get(category, {}):
        result_notes[category].append({
            "text": detail,
            "markers": [{"row": marker, "target": "value", "dates": [date]}],
        })

result_notes["Immunology & Inflammation"].append({
    "text": "September 2019 · The patient recalls feeling extremely unwell with a high fever and nausea "
            "after returning from a holiday in Madagascar.",
    "markers": [
        {"row": "CRP (Conventional)", "target": "value", "dates": ["2019-09-21", "2019-09-24"]},
    ],
})

for month, categories in lab_followups.items():
    if month not in date_columns:
        raise ValueError(f"Laboratory month missing from report columns: {month}")
    for category, observations in categories.items():
        unknown = set(observations) - {row[0] for row in data[category]}
        if unknown:
            raise ValueError(f"Unmapped laboratory results in {category}: {sorted(unknown)}")

result_notes["Vitals & Functional Health"].append({
    "text": "Body sizes were self-reported on September 6, 2026; the actual measurement date was not specified. These are single reported values, not monthly averages. Waist is at the narrowest point; the right upper arm was flexed; shoulder size is circumference, not width. Limb and foot measurements are right-sided; the exact above-ankle landmark is unspecified. The reported rounded weight, fat and muscle values do not replace the device averages. See the <a href='results/Body-Measurements-2026-09-06/Sources.md'>body-measurement source record</a>.",
    "markers": [{"rows": list(body_measurements_2026_09), "target": "value", "dates": ["2026-09"]}],
})
apply_report_overlay(vitals_followups, result_notes["Vitals & Functional Health"], synced_monthly)
result_notes["Vitals & Functional Health"].append({
    "text": "November 7, 2026: waist at the narrowest point; upper arms flexed. Right wrist, ankle, above-ankle and foot measurements carry forward from September. The green waist trend marks progress toward the narrower-waist goal. <a href='results/Body-Measurements-2026-11-07/Sources.md'>Source and measurement details</a>.",
    "markers": [{"rows": list(body_measurements_2026_11 | body_measurements_2026_11_carried_forward), "target": "value", "dates": ["2026-11"]}],
})
existing_vitals = {row[0] for row in data["Vitals & Functional Health"]}
observed_metrics = {metric for metrics in synced_monthly["months"].values() for metric in metrics}
if synced_monthly.get("ffmi_trend") and "FFMI" not in observed_metrics:
    data["Vitals & Functional Health"].append(
        ("FFMI", *("-" for _ in historical_date_columns), "-", "Prior mean")
    )
    existing_vitals.add("FFMI")
    for month, direction in synced_monthly["ffmi_trend"].items():
        vitals_followups.setdefault(month, {})["FFMI"] = direction.capitalize()
for provider_metrics in METRICS.values():
    for metric, (unit, _) in provider_metrics.items():
        if metric in observed_metrics and metric not in existing_vitals:
            data["Vitals & Functional Health"].append(
                (metric, *("-" for _ in historical_date_columns), unit, "-")
            )
            no_score_markers.add(("Vitals & Functional Health", metric))
            existing_vitals.add(metric)
categorical_markers = {metric for metrics in synced_monthly.get("categorical_months", {}).values() for metric in metrics}
for metric in sorted(categorical_markers):
    if metric not in existing_vitals:
        data["Vitals & Functional Health"].append(
            (metric, *("-" for _ in historical_date_columns), "Status", "-")
        )
        existing_vitals.add(metric)
    no_score_markers.add(("Vitals & Functional Health", metric))
vital_contexts = [synced_monthly["months"].get(month, {}) for month in date_columns]
for category, rows in data.items():
    if category == "Vitals & Functional Health":
        # Overlay both follow-up and historical month positions. In particular,
        # July appears exactly once and its source literals stay intact above.
        data[category] = [
            (row[0], *(
                vitals_followups.get(month, {}).get(
                    row[0], dict(zip(historical_date_columns, row[1:-2])).get(month, "-")
                ) for month in date_columns
            ), *row[-2:])
            for row in rows
        ]
    else:
        data[category] = [
            (row[0], *(
                lab_followups.get(month, {}).get(category, {}).get(
                    row[0], dict(zip(historical_date_columns, row[1:-2])).get(month, "-")
                ) for month in date_columns
            ), *row[-2:])
            for row in rows
        ]


def classification_text(value, *, markdown=False):
    text = escape(str(value))
    if markdown:
        if is_bounded(value):
            # A validated leading numeric comparison is literal Markdown;
            # annotation text must retain its HTML escaping.
            text = re.sub(r"^(\s*)&(lt|gt);", lambda match: match[1] + (
                "<" if match[2] == "lt" else ">"), text, count=1)
        text = re.sub(r"([\\`*_{}\[\]()#!|])", r"\\\1", text)
    return text


def format_status(value, status, *, markdown=False, show_neutral=False):
    """Show a status dot only when a classification adds information."""
    if value in {None, "", "-", "—"}:
        return "-"
    color, emoji, label = status
    literal = classification_text(compact_measurement(value), markdown=markdown)
    if emoji == "⚪" and not show_neutral:
        return literal
    if markdown:
        return f"{emoji} {literal}"
    return f'<span title="{escape(label, quote=True)}" style="color:{readable_text_color(color)}; font-weight:bold;">{emoji} {literal}</span>'


def format_microbiota_cell(value, marker, *, markdown=False):
    status = microbiota_status(marker, value)
    cell = format_status(value, status or NEUTRAL, markdown=markdown)
    return cell + "†" if status and status[2] == "small lab association" else cell


def display_metric_name(category, name):
    """Keep provider identity in Source, not in the displayed metric label."""
    if category != "Vitals & Functional Health":
        return name
    return re.sub(r" \((?:Oura|Withings|Garmin)\)$", "", name)


def metric_source(category, name):
    """Resolve explicit provider identity without guessing manual provenance."""
    if category != "Vitals & Functional Health":
        return "-"
    for provider, label in (("oura", "Oura"), ("withings", "Withings"), ("garmin", "Garmin")):
        if name in METRICS[provider] or name in CATEGORICAL_METRICS[provider]:
            return label
    suffix = re.search(r" \((Oura|Withings|Garmin)\)$", name)
    return suffix[1] if suffix else "-"


def visible_vitals_rows(rows):
    """Prefer imported series over superseded app snapshots in covered months.

    These are presentation replacements, not numerical aliases: the original
    snapshots keep their dates, definitions and values in the source history.
    Both mean and minimum sleeping HR must be present because the old July
    transcriptions did not establish which summary they represented.
    """
    replacements = {
        "Resting Heart Rate": ("Average Sleeping HR (Oura)", "Mean Nightly Lowest HR (Oura)"),
        "Sleeping Heart Rate": ("Average Sleeping HR (Oura)", "Mean Nightly Lowest HR (Oura)"),
        "ECG Heart Rate": ("ECG Recorded Heart Rate (Withings)",),
        "Cardiovascular Age Difference (Oura)": ("Cardiovascular Age (Oura)",),
    }
    displayed = {row[0]: dict(zip(date_columns, row[1:-2])) for row in rows}
    visible = []
    for row in rows:
        if row[0] in {"BMI", "Height", "Height (Withings)"}:
            continue  # Keep historical snapshots in the source, outside the display.
        counterparts = replacements.get(row[0], ())
        months = [month for month, value in zip(date_columns, row[1:-2]) if value not in missing_values]
        covered = counterparts and months and all(
            synced_monthly["months"].get(month, {}).get(name, {}).get("value") not in missing_values
            and displayed.get(name, {}).get(month) not in missing_values
            for month in months for name in counterparts
        )
        if not covered:
            visible.append(row)
    return visible


def format_vital_classification(marker, value, *, markdown=False):
    return "; ".join(format_status(text, status or NEUTRAL, markdown=markdown)
                     for text, status in classification_parts(marker, value))


def column_note_numbers(category, rows, index, *, shared_only=False):
    notes_by_row = [set(note_numbers(category, row[0], "value", date_columns[index]))
                    for row in rows if row[index + 1] not in missing_values]
    numbers = set().union(*notes_by_row)
    if shared_only:
        # A source belongs in the header only when it covers every populated
        # result in that column. Mixed sources keep their individual cell notes.
        numbers = {number for number in numbers
                   if result_notes[category][number - 1].get("placement") == "date_header"
                   and all(number in notes for notes in notes_by_row)}
    return sorted(numbers)


def render_result_table_html(category, rows, active_indexes=None, compact=False, notes_in_header=False):
    if active_indexes is None:
        active_indexes = active_date_indexes(rows)
    header_notes = {idx: column_note_numbers(category, rows, idx, shared_only=not notes_in_header)
                    for idx in active_indexes}
    include_trend = category_has_trends(rows, category)
    include_reference = not compact or any(
        target_reference(category, row[0], row[-1]) not in ("-", "") for row in rows
    )
    include_source = any(metric_source(category, row[0]) != "-" for row in rows)
    html = "<table class='has-reference'>" if include_reference else "<table>"
    html += "<tr><th>Metric</th>" if compact else "<tr><th></th>"
    if include_trend:
        html += "<th>Trend</th>"
    for idx in active_indexes:
        label = add_note_sup_html(date_columns[idx], header_notes[idx])
        html += f"<th>{label}</th>"
    html += "<th>Unit</th>"
    if include_reference:
        html += "<th><i>Reference</i></th>"
    if include_source:
        html += "<th class='source-cell'>Source</th>"
    html += "</tr>"
    for row in rows:
        name, values, unit, ref = split_result_row(row)
        display_ref = target_reference(category, name, ref)
        if category == MICROBIOTA_CATEGORY:
            cells = [format_microbiota_cell(values[idx], name) for idx in active_indexes]
        elif category == "Vitals & Functional Health" and name in categorical_markers:
            cells = [format_vital_classification(name, values[idx]) for idx in active_indexes]
        elif "Urinalysis" in category:
            cells = [format_cell_html_urine(values[idx], ref) for idx in active_indexes]
        else:
            cells = [format_cell_html(values[idx], display_ref, category, name,
                                      vital_contexts[idx] if category == "Vitals & Functional Health" else None)
                     for idx in active_indexes]
        html += f'<tr><td title="{escape(name, quote=True)}"><b>{escape(display_metric_name(category, name))}</b></td>'
        if include_trend:
            trend_cell = format_trend_html(values, display_ref, category, name)
            trend_cell = add_note_sup_html(trend_cell, note_numbers(category, name, "trend"))
            html += f"<td>{trend_cell}</td>"
        for idx, cell in zip(active_indexes, cells):
            if not notes_in_header:
                numbers = [number for number in note_numbers(category, name, "value", date_columns[idx])
                           if number not in header_notes[idx]]
                cell = add_note_sup_html(cell, numbers)
            html += f"<td>{cell}</td>"
        html += f"<td>{unit}</td>"
        if include_reference:
            reference_class = " class='reference-cell'" if category == "Vitals & Functional Health" else ""
            html += f"<td{reference_class}>{escape(compact_reference(display_ref))}</td>"
        if include_source:
            html += f"<td class='source-cell'>{metric_source(category, name)}</td>"
        html += "</tr>"
    return html + "</table>"


def render_result_table_md(category, rows, active_indexes=None, compact=False, notes_in_header=False):
    if active_indexes is None:
        active_indexes = active_date_indexes(rows)
    header_notes = {idx: column_note_numbers(category, rows, idx, shared_only=not notes_in_header)
                    for idx in active_indexes}
    include_trend = category_has_trends(rows, category)
    include_reference = not compact or any(
        target_reference(category, row[0], row[-1]) not in ("-", "") for row in rows
    )
    include_source = any(metric_source(category, row[0]) != "-" for row in rows)
    header = "| Metric |" if compact else "|  |"
    sep = "| :--- |"
    if include_trend:
        header += " Trend |"
        sep += " :--- |"
    for idx in active_indexes:
        label = add_note_sup_md(date_columns[idx], header_notes[idx])
        header += f" {label} |"
        sep += " :--- |"
    header += " Unit |"
    sep += " :--- |"
    if include_reference:
        header += " *Reference* |"
        sep += " :--- |"
    if include_source:
        header += " Source |"
        sep += " :--- |"
    md = header + "\n" + sep + "\n"
    for row in rows:
        name, values, unit, ref = split_result_row(row)
        display_ref = target_reference(category, name, ref)
        if category == MICROBIOTA_CATEGORY:
            cells = [format_microbiota_cell(values[idx], name, markdown=True) for idx in active_indexes]
        elif category == "Vitals & Functional Health" and name in categorical_markers:
            cells = [format_vital_classification(name, values[idx], markdown=True) for idx in active_indexes]
        elif "Urinalysis" in category:
            cells = [format_cell_md_urine(values[idx], ref) for idx in active_indexes]
        else:
            cells = [format_cell_md(values[idx], display_ref, category, name,
                                    vital_contexts[idx] if category == "Vitals & Functional Health" else None)
                     for idx in active_indexes]
        line = f"| **{display_metric_name(category, name)}** |"
        if include_trend:
            trend_cell = format_trend_md(values, display_ref, category, name)
            trend_cell = add_note_sup_md(trend_cell, note_numbers(category, name, "trend"))
            line += f" {trend_cell} |"
        for idx, cell in zip(active_indexes, cells):
            if not notes_in_header:
                numbers = [number for number in note_numbers(category, name, "value", date_columns[idx])
                           if number not in header_notes[idx]]
                cell = add_note_sup_md(cell, numbers)
            line += f" {cell} |"
        line += f" {unit} |"
        if include_reference:
            line += f" {compact_reference(display_ref)} |"
        if include_source:
            line += f" {metric_source(category, name)} |"
        md += line + "\n"
    return md


def result_anchor(title, parent=None):
    title = f"{parent}-{title}" if parent else title
    return "results-" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


def render_lab_html(category, rows):
    html = f"<h2 id='{result_anchor(category)}'>{escape(category)}</h2>"
    for group in lab_groups(category, rows):
        if group["title"]:
            html += f"<h3 id='{result_anchor(group['title'], category)}'>{escape(group['title'])}</h3>"
        html += "<div class='table-scroll'>" + render_result_table_html(category, group["rows"]) + "</div>"
    return html + render_result_notes_html(category)


def render_lab_md(category, rows):
    md = f"## {category}\n\n"
    for index, group in enumerate(lab_groups(category, rows)):
        if group["title"]:
            md += ("\n" if index else "") + f"### {group['title']}\n\n"
        md += render_result_table_md(category, group["rows"])
    return md + render_result_notes_md(category) + "\n"


def report_contents(markdown=False):
    def anchor(title, parent=None):
        return markdown_heading_anchor(title) if markdown else result_anchor(title, parent)

    category_groups = (
        ("Overview", ("Biological Age", "Vitals & Functional Health")),
        ("Blood tests", ("Morphology", "Metabolic Health", "Cardiac Health & Coagulation",
                         "Micronutrients", "Immunology & Inflammation", "Tumor Markers",
                         "Infectious Diseases", "Proteinogram", "Hormonal Panel")),
        ("Urine", ("Urinalysis (General)", "Urinalysis (Sediment)", "Urine Chemistry",
                   "Urine Culture", "Toxicology (Urine)")),
        ("Gut", ("Stool Analysis", MICROBIOTA_CATEGORY, "Stool Culture", "Stool Pathogen PCR")),
    )
    sections = []
    included = set()
    for title, categories in category_groups:
        links = [(category, f"#{anchor(category)}") for category in categories if category in data]
        included.update(category for category in categories if category in data)
        if links:
            sections.append((title, links))
        if title == "Overview" and "Vitals & Functional Health" in data:
            groups = layout(visible_vitals_rows(data["Vitals & Functional Health"]))
            links = [(group['title'], f"#{anchor(group['title'], 'vitals')}")
                     for group in groups if not group['details']]
            if any(group['details'] for group in groups):
                links.append(("Detailed device measurements", "#results-vitals-details"))
            if links:
                sections.append(("Vitals", links))
    other = [(category, f"#{anchor(category)}") for category in data if category not in included]
    if other:
        sections.append(("Other results", other))
    imaging_anchor = markdown_heading_anchor("Structural & Diagnostic Imaging") if markdown else "imaging"
    sections.append(("Imaging", [("Examination index", f"#{imaging_anchor}")] + [
        (title, f"#{markdown_heading_anchor(title) if markdown else imaging_group_anchor(title)}") for title, _ in IMAGING_GROUPS
    ]))
    sections.append(("Guide", [("Color legend", "#" + (markdown_heading_anchor("🎨 Color Legend") if markdown else "results-color-legend")),
                               ("Trend legend", "#" + (markdown_heading_anchor("Trend Legend") if markdown else "results-trend-legend")),
                               ("Testing protocol", "README.md#2-testing")]))
    return sections


def render_contents_html():
    html = "<nav class='report-contents' aria-labelledby='report-contents'><h2 id='report-contents'>Contents</h2><dl>"
    for title, links in report_contents():
        items = "".join(f"<li><a href='{escape(href, quote=True)}'>{escape(label)}</a></li>" for label, href in links)
        html += f"<div><dt>{escape(title)}</dt><dd><ul>{items}</ul></dd></div>"
    return html + "</dl></nav>"


def render_contents_md():
    md = "## Contents\n\n"
    for title, links in report_contents(markdown=True):
        md += f"- **{title}:** " + " · ".join(f"[{label}]({href})" for label, href in links) + "\n"
    return md + "\n"


def vitals_intro():
    category = "Vitals & Functional Health"
    measurements = note_sup_html(note_numbers(category, None, "monthly_measurements"))
    counts = note_sup_html(note_numbers(category, None, "classification_counts"))
    classifications = f" and classification counts{counts}" if counts else ""
    return (f"Monthly device summaries{measurements}{classifications} use recorded days only. "
            "The current month is shown to date. Dated snapshots have separate source notes.")


VITALS_DETAILS_INTRO = (
    "Additional source-specific measurements, body segments, estimates and score components. "
    "Device classifications are observed label counts, not monthly averages."
)


SUNGLASSES_FIT = (
    "55□18–145 (55 mm lens width, 18 mm bridge, 145 mm temples). "
    "The matte black rectangular pair marked 4603 fit perfectly."
)


def render_vitals_html(rows):
    category = "Vitals & Functional Health"
    groups = layout(visible_vitals_rows(rows))
    totals = counts(groups)
    html = f"<section class='vitals' id='{result_anchor(category)}'><h2>{escape(category)}</h2>"
    html += f"<p class='section-intro'>{vitals_intro()}</p>"
    for detailed in (False, True):
        selected = [group for group in groups if group['details'] == detailed]
        if not selected:
            continue
        if detailed:
            html += "<a id='results-vitals-details'></a>"
            html += f"<details><summary>Detailed device measurements · {totals['details']} metrics</summary>"
        for group in selected:
            html += f"<section class='metric-group' id='{result_anchor(group['title'], 'vitals')}'><h3>{escape(group['title'])}</h3>"
            if group['title'] == "Body measurements":
                html += f"<p><strong>Sunglasses fit</strong> · {escape(SUNGLASSES_FIT)}</p>"
            html += "<div class='table-scroll'>"
            html += render_result_table_html(category, group['rows'], compact=True,
                                             notes_in_header=group['title'] == "Body measurements")
            html += "</div></section>"
        if detailed:
            html += "</details>"
    html += render_ecg_html(synced_monthly.get("ecg_recordings", []))
    html += "<details class='source-notes'><summary>Sources &amp; calculation notes</summary>"
    html += render_result_notes_html(category) + "</details></section>"
    return html


def render_vitals_md(rows):
    category = "Vitals & Functional Health"
    groups = layout(visible_vitals_rows(rows))
    totals = counts(groups)
    md = f"## {category}\n\n{vitals_intro()}\n\n"
    for detailed in (False, True):
        selected = [group for group in groups if group['details'] == detailed]
        if not selected:
            continue
        if detailed:
            md += f"<details>\n<summary id='results-vitals-details'>Detailed device measurements · {totals['details']} metrics</summary>\n\n"
        for group in selected:
            md += f"### {group['title']}\n\n"
            if group['title'] == "Body measurements":
                md += f"**Sunglasses fit** · {SUNGLASSES_FIT}\n\n"
            md += render_result_table_md(category, group['rows'], compact=True,
                                         notes_in_header=group['title'] == "Body measurements") + "\n"
        if detailed:
            md += "</details>\n\n"
    md += render_ecg_md(synced_monthly.get("ecg_recordings", [])) + "\n\n"
    md += "<details>\n<summary>Sources &amp; calculation notes</summary>\n\n"
    md += render_result_notes_md(category).lstrip() + "\n\n</details>\n\n"
    return md


def microbiota_report_sections(rows):
    lookup = {row[0]: row for row in rows}
    if len(lookup) != len(rows):
        raise ValueError("Duplicate microbiota result names")
    sections = []
    used = set()

    def add(title, names, details):
        selected = [lookup[name] for name in names if name in lookup]
        if selected:
            sections.append({"title": title, "rows": selected, "details": details})
            used.update(row[0] for row in selected)

    add("Overall findings", [row[0] for row in microbiota_summary], False)
    add("Laboratory group assessments", [microbiota_group_name(group) for group in microbiota_groups], False)
    for code, title in microbiota_marker_categories.items():
        add(f"{code}. {title}", [microbiota_marker_name(marker) for marker in microbiota_markers
                                if marker[2].startswith(code)], True)
    add("Additional reported markers", [row[0] for row in rows if row[0] not in used], True)
    return sections


MICROBIOTA_INTRO = (
    "FloraGen. Sample: 2026-07-07 · Report: 2026-08-04."
)
MICROBIOTA_SCALE = (
    "Lab scale −3 to +3, not percentages. 0 = reference; † = small association "
    "with dysbiosis; 🟠 moderate; 🔴 high."
)


def render_microbiota_html(rows):
    sections = microbiota_report_sections(rows)
    count = sum(len(section['rows']) for section in sections if section['details'])
    html = f"<section class='microbiota' id='{result_anchor(MICROBIOTA_CATEGORY)}'><h2>{escape(MICROBIOTA_CATEGORY)}</h2>"
    html += f"<p class='section-intro'>{MICROBIOTA_INTRO}</p>"
    for detailed in (False, True):
        selected = [section for section in sections if section['details'] == detailed]
        if not selected:
            continue
        if detailed:
            html += f"<details><summary>All bacterial markers · {count} results</summary>"
            html += f"<p class='section-intro'>{MICROBIOTA_SCALE}</p>"
        for section in selected:
            html += f"<section class='metric-group'><h3>{escape(section['title'])}</h3><div class='table-scroll'>"
            html += render_result_table_html(MICROBIOTA_CATEGORY, section['rows'], compact=True)
            html += "</div></section>"
        if detailed:
            html += "</details>"
    return (html + "<details><summary>Sources &amp; interpretation</summary>"
            + render_result_notes_html(MICROBIOTA_CATEGORY) + "</details></section>")


def render_microbiota_md(rows):
    sections = microbiota_report_sections(rows)
    count = sum(len(section['rows']) for section in sections if section['details'])
    md = f"## {MICROBIOTA_CATEGORY}\n\n{MICROBIOTA_INTRO}\n\n"
    for detailed in (False, True):
        selected = [section for section in sections if section['details'] == detailed]
        if not selected:
            continue
        if detailed:
            md += f"<details>\n<summary>All bacterial markers · {count} results</summary>\n\n{MICROBIOTA_SCALE}\n\n"
        for section in selected:
            md += f"### {section['title']}\n\n"
            md += render_result_table_md(MICROBIOTA_CATEGORY, section['rows'], compact=True) + "\n"
        if detailed:
            md += "</details>\n\n"
    return (md + "<details>\n<summary>Sources &amp; interpretation</summary>\n\n"
            + render_result_notes_md(MICROBIOTA_CATEGORY) + "\n</details>\n\n")


def render_color_legend_html():
    colors = (
        ("#00008b", "Dark Blue", "Target / low-risk"),
        ("#00bfff", "Light Blue", "Near target / good"),
        ("#006400", "Dark Green", "Acceptable"),
        ("#32cd32", "Light Green", "Normal but not ideal"),
        ("#ffd700", "Yellow", "Watch / mild deviation"),
        ("#ffa500", "Light Orange", "Concern / significant deviation"),
        ("#ff4500", "Dark Orange", "Major deviation"),
        ("#dc3545", "Light Red", "Severe abnormality"),
        ("#8b0000", "Dark Red", "Critical"),
    )
    return "".join(
        f"<li><span style='color:{readable_text_color(color)}; font-weight:bold;'>● {name}</span>: {description}</li>"
        for color, name, description in colors
    )


def generate_html_report(output_path=REPORT_ROOT / "results.html"):
    validate_imaging_sources(REPORT_ROOT)
    html = "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>Health Protocol: Results</title><style>"
    html += f"body {{ font-family: system-ui, sans-serif; padding: 24px; max-width: 1280px; margin: auto; color: #243248; background: {PAGE_BACKGROUND}; line-height: 1.5; }}"
    html += "table { border-collapse: collapse; width: 100%; margin-bottom: 10px; }"
    html += "th, td { border: 1px solid #ddd; padding: 8px; text-align: left; }"
    html += "th { background-color: #f2f2f2; }"
    html += ".note { font-size: 0.9em; color: #555; margin-bottom: 20px; font-style: italic; }"
    html += ".table-notes { font-size: 0.9em; color: #555; margin: -4px 0 20px; }"
    html += ".table-notes p { margin: 3px 0; }"
    html += "sup { font-size: 0.75em; }"
    html += "h1 { font-size: 1.8rem; } h2 { margin-top: 36px; }"
    html += "[id] { scroll-margin-top: 20px; } .report-contents { margin: 20px 0 32px; padding: 18px 22px; background: #f4f7fa; border: 1px solid #dce4ed; border-radius: 8px; }"
    html += ".report-contents h2 { margin: 0 0 12px; font-size: 1.1rem; } .report-contents dl { margin: 0; } .report-contents dl > div { display: grid; grid-template-columns: 100px 1fr; gap: 12px; padding: 7px 0; }"
    html += ".report-contents dt { font-weight: 600; } .report-contents dd { margin: 0; } .report-contents ul { display: flex; flex-wrap: wrap; gap: 6px 18px; list-style: none; margin: 0; padding: 0; }"
    html += ".report-contents a { color: #24598c; text-underline-offset: 3px; } .report-contents a:focus-visible { outline: 2px solid #24598c; outline-offset: 3px; }"
    html += "@media(max-width: 700px) { .report-contents { padding: 14px; font-size: .9rem; } .report-contents dl > div { grid-template-columns: 1fr; gap: 5px; } } @media print { .report-contents { display: none; } }"
    html += ".vitals { margin: 32px 0; } .vitals h2 { margin-bottom: 8px; }"
    html += ".section-intro, .group-description { color: #536278; margin: 6px 0 12px; font-size: 0.92rem; }"
    html += ".section-meta { color: #536278; font-size: 0.85rem; margin: 12px 0 24px; }"
    html += ".metric-group { margin: 28px 0; } .metric-group h3 { font-size: 1.16rem; margin: 0; }"
    html += ".table-scroll { overflow-x: auto; } .vitals table { font-size: 0.9rem; min-width: 640px; margin-bottom: 0; font-variant-numeric: tabular-nums; }"
    html += ".vitals th, .vitals td { border: 0; border-bottom: 1px solid #e2e8f0; padding: 10px 12px; vertical-align: top; }"
    html += ".vitals th { background: #eef3f8; color: #536278; font-size: 0.8rem; white-space: nowrap; }"
    html += ".vitals td:first-child { width: 24%; min-width: 155px; } .vitals td:first-child b { font-weight: 550; }"
    html += f".vitals tr:nth-child(odd) td {{ background: {ALTERNATE_ROW_BACKGROUND}; }}"
    html += ".vitals details { border: 1px solid #dce4ed; border-radius: 8px; margin-top: 16px; padding: 16px 20px; }"
    html += ".vitals summary { cursor: pointer; font-weight: 600; color: #344d6c; } .vitals summary:focus-visible { outline: 2px solid #344d6c; outline-offset: 4px; }"
    html += ".vitals details[open] > summary { margin-bottom: 20px; } .vitals .table-notes { margin: 0; } .vitals .table-notes p { margin: 10px 0; }"
    html += ".microbiota details { border: 1px solid #dce4ed; border-radius: 8px; margin: 16px 0 24px; padding: 16px 20px; } .microbiota summary { cursor: pointer; font-weight: 600; color: #344d6c; }"
    html += ".microbiota .metric-group h3 { margin-bottom: 12px; } .microbiota td:first-child { width: 42%; } .microbiota .table-notes p { margin: 10px 0; }"
    html += ".vitals td.reference-cell { max-width: 16ch; } .vitals .source-cell { width: 1%; min-width: 0; white-space: nowrap; font-size: .8rem; color: #536278; }"
    html += ".microbiota table { min-width: 620px; overflow-wrap: normal; } .microbiota th { white-space: nowrap; } @media(max-width: 700px) { .microbiota td:first-child { width: 160px; min-width: 160px; max-width: 160px; } }"
    html += "@media(max-width: 700px) { body { padding: 12px; overflow-wrap: anywhere; } h1 { font-size: 1.4rem; } .vitals details { padding: 12px; } .vitals td:first-child { width: 150px; min-width: 150px; max-width: 150px; } .vitals td { padding: 8px; } }"
    html += IMAGING_CSS
    html += "</style></head><body>"
    html += "<h1>Health Protocol: Results &amp; Imaging</h1>"
    html += render_contents_html()
    html += "<div id='measurements'>"
    # Patient info removed
    
    for category, rows in data.items():
        if category == "Vitals & Functional Health":
            html += render_vitals_html(rows)
        elif category == MICROBIOTA_CATEGORY:
            html += render_microbiota_html(rows)
        else:
            html += render_lab_html(category, rows)

    html += "</div>"
    # Dated imaging records use their own source catalog, not monthly lab columns.
    html += render_imaging_html()

    # Legend
    html += "<h3 id='results-color-legend'>🎨 Color Legend</h3><ul>"
    html += render_color_legend_html()
    html += "<li>⚪ Context-dependent: no standalone health classification</li>"
    html += "</ul>"
    html += "<p class='note'>Single-result colors use marker-specific health targets when available, otherwise the lab reference range or qualitative reference. Blue does not mean higher or lower is always better; capped high-good targets are used where current evidence supports an upper comfort band.</p>"
    html += "<p class='note'><a href='results/Reference-Guide.md'>Reference sources and methods</a> · <a href='results/Labs-2026-09-16/Sources.md'>September laboratory sources</a>.</p>"

    html += "<h3 id='results-trend-legend'>Trend Legend</h3><ul>"
    for label, definition in trend_definitions.items():
        html += f"<li><span style='font-weight:bold;'>{definition['emoji']} {label}</span>: {definition['description'].capitalize()}</li>"
    html += "<li><b>-</b>: not enough comparable completed results</li>"
    html += "<li><b>Vitals</b>: 🟢 favorable trend; 🟡 unfavorable trend; ⚪ small change, unchanged target position or context-dependent change.</li>"
    html += "<li><b>Microbiota ↑ +value / ↓ −value / → 0</b>: numerical change on the laboratory scale, not a health judgment.</li>"
    html += "</ul>"
    html += "<p class='note'>Compares the latest two completed results using marker-specific targets and small-change filters. <a href='results/Reference-Guide.md#reading-trends'>Trend details</a>.</p>"

    html += "</body></html>"
    
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)

def generate_md_report(output_path=REPORT_ROOT / "results.md"):
    validate_imaging_sources(REPORT_ROOT)
    md = "# Health Protocol: Results & Imaging\n\n"
    md += render_contents_md()
    # Patient info removed

    for category, rows in data.items():
        if category == "Vitals & Functional Health":
            md += render_vitals_md(rows)
        elif category == MICROBIOTA_CATEGORY:
            md += render_microbiota_md(rows)
        else:
            md += render_lab_md(category, rows)

    # Add Imaging Section
    md += render_imaging_md()

    # Legend
    md += "### 🎨 Color Legend\n"
    md += "*   🔵 **Target / low-risk**: At target or very close to target\n"
    md += "*   🟢 **Acceptable / normal**: Clinically acceptable but not ideal target\n"
    md += "*   🟡 **Watch**: Mild meaningful deviation from target or range\n"
    md += "*   🟠 **Concern**: Significant deviation from target or range\n"
    md += "*   🔴 **Critical**: Severe or critical deviation\n"
    md += "*   ⚪ **Context-dependent**: No standalone health classification\n\n"
    md += "[Reference sources and methods](results/Reference-Guide.md) · [September laboratory sources](results/Labs-2026-09-16/Sources.md).\n\n"
    md += "> **Color method:** Single-result emojis use marker-specific health targets when available, otherwise the lab reference range or qualitative reference. Blue does not mean higher or lower is always better; capped high-good targets are used where current evidence supports an upper comfort band.\n\n"
    md += "### Trend Legend\n"
    for label, definition in trend_definitions.items():
        md += f"*   {definition['emoji']} **{label}**: {definition['description'].capitalize()}\n"
    md += "*   **-**: Not enough comparable completed results\n\n"
    md += "*   **Vitals**: 🟢 Favorable trend; 🟡 unfavorable trend; ⚪ small change, unchanged target position or context-dependent change\n"
    md += "*   **Microbiota ↑ +value / ↓ −value / → 0**: Numerical change on the laboratory scale, not a health judgment\n\n"
    md += "> **Trend method:** Compares the latest two completed results using marker-specific targets and small-change filters. [Trend details](results/Reference-Guide.md#reading-trends).\n\n"
    md += "> **Note:** See `results.html` for detailed color gradients.\n"

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(md)

if __name__ == "__main__":
    output_dir = Path(os.environ.get("HEALTH_PROTOCOL_REPORT_DIR", REPORT_ROOT))
    generate_html_report(output_dir / "results.html")
    generate_md_report(output_dir / "results.md")
