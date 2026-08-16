"""Test suite for Public APIs, Security Auditor, Financial Advisor, and QoL suites."""

import json
import pytest

from src.mcp.tools.financial_advisor.service import FinancialAdvisorService
from src.mcp.tools.public_apis.service import PublicApiService
from src.mcp.tools.qol_tools.service import QoLService
from src.mcp.tools.security_audit.service import SecurityAuditService


def test_public_apis_currency_and_dictionary():
    svc = PublicApiService()

    # 1. Currency Convert
    res_str = svc.convert_currency_payload({"amount": 100, "from_currency": "USD", "to_currency": "INR"})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert data["converted_amount"] > 1000

    # 2. Word Definition
    res_str = svc.get_word_definition_payload({"word": "freedom"})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert data["word"] == "freedom"
    assert len(data["meanings"]) >= 1


def test_security_auditor_code_and_rules():
    svc = SecurityAuditService()

    # Test code with dangerous eval and hardcoded OpenAI key
    vuln_code = """
import os
def run_user_code(user_input):
    api_key = "sk-1234567890abcdef1234567890abcdef12"
    result = eval(user_input)
    return result
"""
    res_str = svc.audit_source_code_payload({"code": vuln_code})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert data["total_findings"] >= 2
    assert any(f["rule"] == "OpenAI API Key" for f in data["findings"])
    assert any("eval" in f["rule"].lower() for f in data["findings"])


def test_financial_advisor_calculations():
    svc = FinancialAdvisorService()

    # 1. Compound Interest
    res_str = svc.calculate_compound_interest_payload({
        "principal": 10000,
        "annual_rate_percent": 10,
        "years": 5,
        "monthly_contribution": 500,
    })
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert data["final_future_value"] > (10000 + 500 * 60)
    assert len(data["yearly_milestones"]) == 5

    # 2. Budget Allocation
    res_str = svc.calculate_budget_allocation_payload({"monthly_income": 6000})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert data["rule_50_30_20"]["needs_50_percent"]["amount"] == 3000
    assert data["rule_50_30_20"]["savings_investments_20_percent"]["amount"] == 1200

    # 3. Principles
    res_str = svc.get_financial_principles_payload({"topic": "leverage"})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert "Naval" in data["principle"]["title"]


def test_qol_system_health_and_units():
    svc = QoLService()

    # 1. System Health
    res_str = svc.get_system_health_payload()
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert "cpu" in data
    assert "ram" in data
    assert data["ram"]["total_gb"] > 0

    # 2. Unit Conversions
    # Celsius to Fahrenheit
    res_str = svc.convert_units_payload({"value": 100, "from_unit": "c", "to_unit": "f"})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert "212" in data["to"]

    # GB to MB
    res_str = svc.convert_units_payload({"value": 2, "from_unit": "gb", "to_unit": "mb"})
    data = json.loads(res_str)
    assert data["status"] == "success"
    assert "2048" in data["to"]
