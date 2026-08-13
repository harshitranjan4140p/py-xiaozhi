from src.awareness.activity import WindowsActivityDetector
from src.awareness.mail_priority import MailPrioritizer
from src.plugins.proactive import ProactivePlugin


def test_urgent_email_is_high_priority_and_summarized():
    assessment = MailPrioritizer().assess(
        {
            "from": "Professor Rao <professor@example.edu>",
            "subject": "Urgent: action required today",
            "snippet": "Please submit the signed form before today's deadline. Thank you.",
            "important": True,
        }
    )

    assert assessment.priority == "high"
    assert assessment.score >= 3
    assert "submit the signed form" in assessment.summary


def test_newsletter_stays_low_priority():
    assessment = MailPrioritizer().assess(
        {
            "from": "Store Deals <no-reply@example.com>",
            "subject": "Weekly newsletter and sale",
            "snippet": "Recommended for you. Unsubscribe at any time.",
        }
    )

    assert assessment.priority == "low"


def test_spoken_alert_redacts_verification_code():
    prioritizer = MailPrioritizer()
    assessment = prioritizer.assess(
        {
            "from": "Security <security@example.com>",
            "subject": "Security alert",
            "snippet": "Your verification code is 918274. Do not share it.",
        }
    )

    spoken = prioritizer.spoken_alert("main", assessment)
    assert "918274" not in spoken
    assert "[redacted]" in spoken


def test_youtube_foreground_is_reported_without_quieting(monkeypatch):
    detector = WindowsActivityDetector()
    monkeypatch.setattr("src.awareness.activity.os.name", "nt")
    monkeypatch.setattr(
        detector, "_foreground", lambda: ("brave.exe", "Video title - YouTube")
    )
    monkeypatch.setattr(detector, "_active_call_microphone_app", lambda: None)

    snapshot = detector.snapshot()

    assert snapshot.mode == "media"
    assert snapshot.quiet is False


def test_call_microphone_takes_priority(monkeypatch):
    detector = WindowsActivityDetector()
    monkeypatch.setattr("src.awareness.activity.os.name", "nt")
    monkeypatch.setattr(detector, "_foreground", lambda: ("code.exe", "Work"))
    monkeypatch.setattr(detector, "_active_call_microphone_app", lambda: "Discord")

    snapshot = detector.snapshot()

    assert snapshot.mode == "call"
    assert snapshot.microphone_app == "Discord"


def test_discord_foreground_is_reported_without_quieting(monkeypatch):
    detector = WindowsActivityDetector()
    monkeypatch.setattr("src.awareness.activity.os.name", "nt")
    monkeypatch.setattr(detector, "_foreground", lambda: ("Discord.exe", "Friends"))
    monkeypatch.setattr(detector, "_active_call_microphone_app", lambda: None)

    snapshot = detector.snapshot()

    assert snapshot.mode == "communication"
    assert snapshot.quiet is False


def test_whatsapp_foreground_is_reported_without_quieting(monkeypatch):
    detector = WindowsActivityDetector()
    monkeypatch.setattr("src.awareness.activity.os.name", "nt")
    monkeypatch.setattr(
        detector, "_foreground", lambda: ("ApplicationFrameHost.exe", "WhatsApp")
    )
    monkeypatch.setattr(detector, "_active_call_microphone_app", lambda: None)

    snapshot = detector.snapshot()

    assert snapshot.mode == "communication"
    assert snapshot.quiet is False


def test_proactive_plugin_has_no_activity_quiet_gate():
    plugin = ProactivePlugin()

    assert not hasattr(plugin, "_activity_detector")
