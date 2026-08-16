"""Defensive Security & Source Code Vulnerability Auditor."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
import requests

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class SecurityAuditService:
    """Defensive security auditor for local codebases and web endpoints."""

    # Static pattern rules for source code vulnerability detection
    SECRET_PATTERNS = [
        ("OpenAI API Key", r"sk-[a-zA-Z0-9]{32,}", "HIGH"),
        ("GitHub Personal Access Token", r"ghp_[a-zA-Z0-9]{36}", "HIGH"),
        ("AWS Access Key ID", r"(?:AKIA|ABIA|ACCA)[0-9A-Z]{16}", "HIGH"),
        ("Generic Private Key", r"-----BEGIN (?:RSA|OPENSSH|EC) PRIVATE KEY-----", "CRITICAL"),
        ("Hardcoded Password", r"""(?i)(?:password|passwd|pwd|secret|api_key|token)\s*=\s*['"][^'"]{6,}['"]""", "MEDIUM"),
    ]

    INSECURE_CODE_PATTERNS = [
        ("Dangerous eval/exec", r"\b(?:eval|exec)\s*\(", "HIGH", "Avoid dynamic code execution with eval/exec; use safe parsers like ast.literal_eval."),
        ("Command Injection Risk (os.system/popen with formatted string)", r"""(?:os\.system|subprocess\.Popen|subprocess\.run)\s*\(\s*f?['"].*?(?:%s|\{[^}]+\})""", "HIGH", "Use subprocess.run with argument lists (shell=False) to prevent command injection."),
        ("SQL Injection Vector", r"""(?i)(?:SELECT|INSERT|UPDATE|DELETE)\s+.*?WHERE.*?\+\s*[a-zA-Z_]""", "HIGH", "Use parameterized SQL queries / ORM placeholders instead of string concatenation."),
        ("Insecure Deserialization (pickle.loads)", r"\bpickle\.loads\s*\(", "HIGH", "Do not unpickle untrusted data; use JSON or Protocol Buffers."),
        ("DOM XSS Risk (innerHTML assignment)", r"""(?:\.innerHTML\s*=\s*|\bdangerouslySetInnerHTML)""", "MEDIUM", "Use textContent or sanitized DOM elements to avoid Cross-Site Scripting (XSS)."),
    ]

    def audit_source_code_payload(self, args: dict[str, Any]) -> str:
        """Audit source code file or raw snippet for secrets and vulnerabilities."""
        target_path = (args.get("file_path") or "").strip()
        raw_code = (args.get("code") or "").strip()

        code_to_check = ""
        source_name = "raw_snippet"

        if target_path:
            p = Path(target_path)
            if not p.exists() or not p.is_file():
                return _json({"status": "error", "message": f"File not found: {target_path}"})
            try:
                code_to_check = p.read_text(encoding="utf-8", errors="ignore")
                source_name = str(p)
            except Exception as e:
                return _json({"status": "error", "message": f"Failed to read file: {e}"})
        elif raw_code:
            code_to_check = raw_code
        else:
            return _json({"status": "error", "message": "Either file_path or code must be provided."})

        findings = []
        lines = code_to_check.splitlines()

        # Check for exposed secrets
        for secret_name, pattern, severity in self.SECRET_PATTERNS:
            for idx, line in enumerate(lines, start=1):
                if re.search(pattern, line):
                    findings.append({
                        "category": "Hardcoded Secret / Token",
                        "rule": secret_name,
                        "severity": severity,
                        "line_number": idx,
                        "snippet": line.strip()[:80],
                        "remediation": "Move secrets into environment variables (.env) or a secure secrets manager.",
                    })

        # Check for dangerous code patterns
        for rule_name, pattern, severity, remediation in self.INSECURE_CODE_PATTERNS:
            for idx, line in enumerate(lines, start=1):
                if re.search(pattern, line):
                    findings.append({
                        "category": "Insecure Code Pattern",
                        "rule": rule_name,
                        "severity": severity,
                        "line_number": idx,
                        "snippet": line.strip()[:80],
                        "remediation": remediation,
                    })

        # Calculate security score
        high_count = sum(1 for f in findings if f["severity"] in ("CRITICAL", "HIGH"))
        med_count = sum(1 for f in findings if f["severity"] == "MEDIUM")
        score = max(0, 100 - (high_count * 25 + med_count * 10))

        grade = "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "F"

        return _json({
            "status": "success",
            "source": source_name,
            "total_lines": len(lines),
            "security_score": score,
            "security_grade": grade,
            "total_findings": len(findings),
            "findings": findings,
        })

    def audit_website_security_payload(self, args: dict[str, Any]) -> str:
        """Inspect web endpoint for HTTPS, defensive security headers, and leakage."""
        raw_url = (args.get("url") or "").strip()
        if not raw_url:
            return _json({"status": "error", "message": "url parameter is required."})

        if not raw_url.startswith(("http://", "https://")):
            target_url = f"https://{raw_url}"
        else:
            target_url = raw_url

        try:
            resp = requests.get(target_url, timeout=8.0, headers={"User-Agent": "RenAI-SecurityAuditor/1.0"}, allow_redirects=True)
            headers = resp.headers

            security_checks = []
            score = 100

            # 1. HTTPS Check
            is_https = resp.url.startswith("https://")
            if is_https:
                security_checks.append({"check": "HTTPS Transport", "status": "PASS", "detail": "Traffic is encrypted via HTTPS."})
            else:
                score -= 30
                security_checks.append({"check": "HTTPS Transport", "status": "FAIL", "detail": "Site does not enforce HTTPS encryption."})

            # 2. Strict-Transport-Security (HSTS)
            if "Strict-Transport-Security" in headers:
                security_checks.append({"check": "HSTS Header", "status": "PASS", "detail": headers["Strict-Transport-Security"]})
            else:
                score -= 15
                security_checks.append({"check": "HSTS Header", "status": "WARN", "detail": "Missing Strict-Transport-Security header (vulnerable to SSL stripping)."})

            # 3. Content-Security-Policy (CSP)
            if "Content-Security-Policy" in headers:
                security_checks.append({"check": "Content-Security-Policy (CSP)", "status": "PASS", "detail": "CSP header configured."})
            else:
                score -= 20
                security_checks.append({"check": "Content-Security-Policy (CSP)", "status": "WARN", "detail": "Missing Content-Security-Policy (XSS mitigation)."})

            # 4. X-Frame-Options (Clickjacking Protection)
            if "X-Frame-Options" in headers or "frame-ancestors" in headers.get("Content-Security-Policy", ""):
                security_checks.append({"check": "Clickjacking Protection", "status": "PASS", "detail": headers.get("X-Frame-Options", "CSP frame-ancestors")})
            else:
                score -= 15
                security_checks.append({"check": "Clickjacking Protection", "status": "WARN", "detail": "Missing X-Frame-Options (page can be embedded in iframes)."})

            # 5. X-Content-Type-Options (MIME Sniffing)
            if headers.get("X-Content-Type-Options", "").lower() == "nosniff":
                security_checks.append({"check": "MIME Sniffing (X-Content-Type-Options)", "status": "PASS", "detail": "nosniff enabled."})
            else:
                score -= 10
                security_checks.append({"check": "MIME Sniffing (X-Content-Type-Options)", "status": "WARN", "detail": "Missing X-Content-Type-Options: nosniff header."})

            # 6. Server Disclosure
            server_banner = headers.get("Server") or headers.get("X-Powered-By")
            if server_banner:
                security_checks.append({"check": "Server Banner Disclosure", "status": "INFO", "detail": f"Server discloses version info: '{server_banner}'. Consider hiding it."})
            else:
                security_checks.append({"check": "Server Banner Disclosure", "status": "PASS", "detail": "Server information is hidden."})

            score = max(0, score)
            grade = "A+" if score >= 95 else "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 55 else "F"

            return _json({
                "status": "success",
                "target_url": target_url,
                "final_url": resp.url,
                "status_code": resp.status_code,
                "security_score": score,
                "security_grade": grade,
                "checks": security_checks,
            })
        except Exception as e:
            logger.warning("Website security audit failed: %s", e)
            return _json({
                "status": "error",
                "message": f"Failed to audit website '{target_url}': {e}",
            })
