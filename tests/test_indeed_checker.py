import pytest

from bot import build_analysis_prompt, parse_structured_job_post, validate_job_post_fields


def test_parse_plan_c_message_extracts_title_location_and_description():
    message = """Title: CDL A Truck Driver
Location: Dallas, TX
Description: Haul dry van freight. Pay is $1,500-$1,800 weekly. Home weekly."""

    parsed = parse_structured_job_post(message)

    assert parsed == {
        "title": "CDL A Truck Driver",
        "location": "Dallas, TX",
        "description": "Haul dry van freight. Pay is $1,500-$1,800 weekly. Home weekly.",
    }


def test_parse_plan_c_message_allows_multiline_description():
    message = """Title: CDL A Truck Driver
Location: Dallas, TX
Description:
Haul dry van freight.
Benefits include medical and dental.
Home weekly."""

    parsed = parse_structured_job_post(message)

    assert parsed["description"] == "Haul dry van freight.\nBenefits include medical and dental.\nHome weekly."


def test_validate_requires_all_three_structured_fields():
    fields = {"title": "CDL A", "location": "", "description": "Short"}

    errors = validate_job_post_fields(fields)

    assert "Location is required." in errors
    assert "Description should include the full job post details, not just a short note." in errors


def test_analysis_prompt_includes_indeed_policy_title_location_and_description():
    fields = {
        "title": "$$$ CDL DRIVER NEEDED NOW $$$",
        "location": "Dallas, TX",
        "description": "Competitive pay. CDL driver CDL driver CDL driver.",
    }

    prompt = build_analysis_prompt(fields)

    assert "INDEED POLICY CHECKLIST" in prompt
    assert "Title:" in prompt
    assert "Location:" in prompt
    assert "Description:" in prompt
    assert "no clickbait" in prompt.lower()
    assert "accurate, specific, and not misleading" in prompt.lower()
    assert "keyword stuffing" in prompt.lower()
    assert "specific pay" in prompt.lower()
