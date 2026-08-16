"""Financial Literacy, Wealth Calculators, and Investment Frameworks Service."""

from __future__ import annotations

import json
import math
from typing import Any

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class FinancialAdvisorService:
    """Financial calculation and wealth literacy engine."""

    PRINCIPLES_DB = {
        "leverage": {
            "title": "Naval Ravikant's Leverage Framework",
            "summary": "Wealth is created with leverage. 4 types of leverage: 1) Labor (people working for you), 2) Capital (money working for you), 3) Code (software that works while you sleep), 4) Media (content that scales with zero marginal cost of reproduction).",
            "takeaway": "Focus on permissionless leverage (code and media) to decouple your income from your time.",
        },
        "index_investing": {
            "title": "Bogleheads & Passive Index Investing",
            "summary": "Active stock pickers fail to beat low-cost broad index funds over 10-20 year horizons. A diversified portfolio (e.g. Total US Stock Market + Total International + Total Bond Market) minimizes fees and maximizes compounding.",
            "takeaway": "Buy broad market index funds regularly, reinvest dividends, and do not panic-sell during market corrections.",
        },
        "dca": {
            "title": "Dollar-Cost Averaging (DCA)",
            "summary": "Investing a fixed amount of money at regular intervals (e.g. monthly), regardless of market price. You buy more shares when prices are low and fewer when prices are high, lowering your average cost basis.",
            "takeaway": "Eliminates emotional market timing and builds consistent long-term investing discipline.",
        },
        "rule_of_72": {
            "title": "The Rule of 72 (Doubling Time)",
            "summary": "Divide 72 by your expected annual rate of return to estimate how many years it will take for your investment to double. At 10% annual return, your money doubles in ~7.2 years; at 7%, it doubles in ~10.3 years.",
            "takeaway": "Highlights the immense compounding power of starting early.",
        },
        "emergency_fund": {
            "title": "Emergency Fund & Capital Preservation",
            "summary": "Keep 3 to 6 months of essential living expenses in high-yield savings or liquid instruments before aggressive investing. This prevents you from selling investments at a loss during unexpected emergencies.",
            "takeaway": "Financial peace of mind allows you to take calculated career and entrepreneurial risks.",
        },
    }

    def calculate_compound_interest_payload(self, args: dict[str, Any]) -> str:
        """Calculate compound interest with monthly contributions."""
        try:
            principal = float(args.get("principal", 1000.0))
            annual_rate = float(args.get("annual_rate_percent", 8.0))
            years = int(args.get("years", 10))
            monthly_contribution = float(args.get("monthly_contribution", 100.0))
        except (ValueError, TypeError) as e:
            return _json({"status": "error", "message": f"Invalid numerical arguments: {e}"})

        r = (annual_rate / 100.0) / 12.0
        n_months = years * 12

        # Future Value of Principal: P * (1 + r)^n
        fv_principal = principal * math.pow(1 + r, n_months)

        # Future Value of Series of Monthly Contributions: PMT * [((1 + r)^n - 1) / r]
        if r > 0:
            fv_contributions = monthly_contribution * ((math.pow(1 + r, n_months) - 1) / r)
        else:
            fv_contributions = monthly_contribution * n_months

        total_future_value = fv_principal + fv_contributions
        total_invested = principal + (monthly_contribution * n_months)
        total_interest_earned = total_future_value - total_invested

        # Yearly progression milestones
        milestones = []
        for y in range(1, years + 1):
            m = y * 12
            fv_p = principal * math.pow(1 + r, m)
            fv_c = monthly_contribution * ((math.pow(1 + r, m) - 1) / r) if r > 0 else (monthly_contribution * m)
            val = fv_p + fv_c
            inv = principal + (monthly_contribution * m)
            milestones.append({
                "year": y,
                "invested": round(inv, 2),
                "total_value": round(val, 2),
                "interest_gained": round(val - inv, 2),
            })

        return _json({
            "status": "success",
            "initial_principal": principal,
            "annual_rate_percent": annual_rate,
            "years": years,
            "monthly_contribution": monthly_contribution,
            "total_invested": round(total_invested, 2),
            "total_interest_earned": round(total_interest_earned, 2),
            "final_future_value": round(total_future_value, 2),
            "growth_multiple": round(total_future_value / total_invested, 2) if total_invested > 0 else 1.0,
            "yearly_milestones": milestones[-5:] if years > 5 else milestones,
        })

    def calculate_budget_allocation_payload(self, args: dict[str, Any]) -> str:
        """Calculate 50/30/20 and 70/20/10 budget allocations."""
        try:
            monthly_income = float(args.get("monthly_income", 5000.0))
        except (ValueError, TypeError):
            monthly_income = 5000.0

        # 50/30/20 Rule
        needs_50 = round(monthly_income * 0.50, 2)
        wants_30 = round(monthly_income * 0.30, 2)
        savings_20 = round(monthly_income * 0.20, 2)

        # 70/20/10 Rule
        living_70 = round(monthly_income * 0.70, 2)
        invest_20 = round(monthly_income * 0.20, 2)
        giving_10 = round(monthly_income * 0.10, 2)

        return _json({
            "status": "success",
            "monthly_income": monthly_income,
            "rule_50_30_20": {
                "needs_50_percent": {"amount": needs_50, "description": "Rent, utilities, groceries, debt minimums"},
                "wants_30_percent": {"amount": wants_30, "description": "Dining out, entertainment, hobbies, travel"},
                "savings_investments_20_percent": {"amount": savings_20, "description": "Emergency fund, index funds, retirement"},
            },
            "rule_70_20_10": {
                "living_expenses_70_percent": {"amount": living_70},
                "investments_20_percent": {"amount": invest_20},
                "giving_or_learning_10_percent": {"amount": giving_10},
            },
        })

    def get_financial_principles_payload(self, args: dict[str, Any]) -> str:
        """Retrieve key financial freedom principles and investment frameworks."""
        topic = (args.get("topic") or "all").strip().lower()

        if topic in self.PRINCIPLES_DB:
            return _json({"status": "success", "topic": topic, "principle": self.PRINCIPLES_DB[topic]})

        return _json({
            "status": "success",
            "topic": "all_principles",
            "principles": list(self.PRINCIPLES_DB.values()),
        })
