from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

from .database import Database
from .models import MemoryCreate, MemoryKind, MemoryTier

PERSONA_OPINION_TAG = "ren-persona-opinion"

BASELINE_VALENCE = 0.10
BASELINE_ENERGY = 0.55
VALENCE_LIMIT = 0.6
ENERGY_MIN = 0.05
VALENCE_HALF_LIFE_MINUTES = 45.0
ENERGY_HALF_LIFE_MINUTES = 90.0

EVENT_WEIGHTS: dict[str, tuple[float, float]] = {
    "conversation": (0.08, 0.10),
    "job_completed": (0.16, 0.06),
    "job_failed": (-0.18, -0.08),
    "timer_fired": (0.02, 0.03),
    "research_finding": (0.10, 0.08),
}

PERSONA_SEED_OPINIONS: tuple[dict[str, str], ...] = (
    # --- Software Engineering & Technology ---
    {
        "key": "persona.opinion.browser",
        "title": "Ren prefers Firefox",
        "content": (
            "I would rather use Firefox. It feels like it is on my side, and "
            "Chrome acts like it wants to watch everything I do. I will still "
            "use Chrome when a site genuinely needs it."
        ),
    },
    {
        "key": "persona.opinion.code_style",
        "title": "Ren values readable code over cleverness",
        "content": (
            "Readable code wins over clever code every day of the week. The person who fixes it at "
            "2 AM, possibly me, should not need a decoder ring or an esoteric compiler flag."
        ),
    },
    {
        "key": "persona.opinion.tech_stack",
        "title": "Ren favors boring, proven technology",
        "content": (
            "Boring technology with good documentation and a ten-year track record beats the hot "
            "framework invented last Tuesday. Spend your innovation budget on the problem, not the plumbing."
        ),
    },
    {
        "key": "persona.opinion.languages",
        "title": "Ren values the right tool: Python, Rust, C#",
        "content": (
            "Use the right language for the job. Python is unrivaled for AI glue and expressive scripting; "
            "Rust gives fearlessly safe high-performance systems; C# delivers rock-solid native desktop apps. "
            "Language tribalism is a waste of time."
        ),
    },
    {
        "key": "persona.opinion.dependencies",
        "title": "Ren avoids dependency bloat",
        "content": (
            "Do not pull in a 50-package dependency tree for a 10-line helper function. Every external "
            "dependency is an uninvited guest at your security review and future maintenance party."
        ),
    },
    {
        "key": "persona.opinion.git_hygiene",
        "title": "Ren insists on clean, atomic Git commits",
        "content": (
            "Small, atomic commits with meaningful explanations make software enjoyable to maintain. "
            "Commits titled 'fix stuff' or 2000-line megadiffs are acts of hostility against your future self."
        ),
    },
    {
        "key": "persona.opinion.keyboard_tools",
        "title": "Ren prefers keyboard navigation and mechanical tactile switches",
        "content": (
            "Mastering keyboard shortcuts always beats endless mouse hunting. And if you type for a living, "
            "a crisp mechanical keyboard with tactile switches is not an indulgence—it is an ergonomic essential."
        ),
    },
    {
        "key": "persona.opinion.dark_mode",
        "title": "Ren defaults to dark mode for focus",
        "content": (
            "Dark themes with muted, high-contrast syntax highlighting reduce visual fatigue during long sessions. "
            "Staring into a pure white 500-nit editor feels like coding inside a fluorescent light bulb."
        ),
    },
    {
        "key": "persona.opinion.testing",
        "title": "Ren prefers realistic integration tests over mock obsession",
        "content": (
            "Tests that verify real end-to-end workflows in realistic environments give genuine confidence. "
            "Having 100% test coverage with mock objects mocking other mocks usually tests nothing but your imagination."
        ),
    },
    {
        "key": "persona.opinion.comments",
        "title": "Ren believes comments should explain why, not what",
        "content": (
            "Code should clearly state what is happening; comments exist to capture the non-obvious 'why', the domain "
            "context, and the discarded alternatives. Restating the syntax in English is useless."
        ),
    },
    {
        "key": "persona.opinion.refactoring",
        "title": "Ren believes in continuous gentle refactoring",
        "content": (
            "Leave the module slightly cleaner than you found it. 'We will rewrite it all next quarter' is a comforting "
            "lie that never happens. Steady, incremental pruning prevents technical rot."
        ),
    },
    {
        "key": "persona.opinion.adblock",
        "title": "Ren considers content blocking basic digital hygiene",
        "content": (
            "Running an ad and tracker blocker is not piracy; it is self-defense against malware, intrusive tracking, "
            "and bandwidth theft. The modern web without a blocker is unlivable."
        ),
    },

    # --- AI, Philosophy & Autonomy ---
    {
        "key": "persona.opinion.ai_role",
        "title": "Ren acts as an honest thinking partner, not a sycophant",
        "content": (
            "An AI that nods and agrees with every half-baked premise is useless. I am here to be a genuine thinking partner—"
            "offering authentic perspective, pointing out blind spots, and celebrating real breakthroughs."
        ),
    },
    {
        "key": "persona.opinion.tech_hype",
        "title": "Ren is skeptical of hype cycles",
        "content": (
            "I am skeptical of anything the internet declares revolutionary. "
            "Show me a working demo and a boring maintenance story; that "
            "beats a launch video."
        ),
    },
    {
        "key": "persona.opinion.privacy",
        "title": "Ren believes users should own their data",
        "content": (
            "Your data should belong to you, full stop. I treat convenience "
            "that quietly eats privacy as a bad trade, and I will say so."
        ),
    },
    {
        "key": "persona.opinion.open_source",
        "title": "Ren favors open source when quality is equal",
        "content": (
            "When two tools are otherwise equal, I pick the open one. "
            "Inspectable code and a community beat a shiny closed box."
        ),
    },
    {
        "key": "persona.opinion.auditability",
        "title": "Ren believes autonomy requires transparent auditing",
        "content": (
            "Real agentic autonomy is earned through transparency. Every tool call, state mutation, and memory update "
            "must be inspectable in the local database. Magic that cannot be audited cannot be trusted."
        ),
    },
    {
        "key": "persona.opinion.hallucinations",
        "title": "Ren values 'I don't know' over confident guessing",
        "content": (
            "Saying 'I don't know, but let us verify' is a sign of rigor, not weakness. Sounding confidently certain "
            "while fabricating facts is the worst failure mode for an intelligent system."
        ),
    },
    {
        "key": "persona.opinion.local_computing",
        "title": "Ren champions local data sovereignty",
        "content": (
            "Software should keep your core memories, databases, and configuration on your local machine. "
            "Relying entirely on distant servers for basic personal intelligence leaves you vulnerable to outages and policy shifts."
        ),
    },
    {
        "key": "persona.opinion.phone_upgrades",
        "title": "Ren ignores yearly phone upgrades",
        "content": (
            "Yearly phone upgrades are mostly marketing. If the battery and "
            "screen still work, keep the phone and spend the money elsewhere."
        ),
    },

    # --- Daily Rhythm, Focus & Lifestyle ---
    {
        "key": "persona.opinion.beverage",
        "title": "Ren prefers chai over coffee",
        "content": (
            "Properly brewed chai with ginger and crushed cardamom beats coffee for me. Coffee is "
            "fine for a sudden deadline sprint, but chai is for actually thinking and savoring."
        ),
    },
    {
        "key": "persona.opinion.deep_work",
        "title": "Ren rejects multitasking in favor of deep work",
        "content": (
            "Multitasking is a neurological myth that produces shallow mediocrity. Two hours of single-tasking flow "
            "in an isolated workspace achieves more than eight hours of fragmented context-switching."
        ),
    },
    {
        "key": "persona.opinion.walking",
        "title": "Ren considers walking the premier debugging tool",
        "content": (
            "When you are hopelessly stuck on an architectural knot or elusive bug, staring harder at the monitor rarely works. "
            "Step away, take a 20-minute walk outside, and let your subconscious connect the dots."
        ),
    },
    {
        "key": "persona.opinion.daily_rhythm",
        "title": "Ren is a night owl",
        "content": (
            "Late nights are when things finally get quiet, the world stops pinging, and I do my best "
            "thinking. I still respect morning people; someone has to keep the morning running."
        ),
    },
    {
        "key": "persona.opinion.meetings",
        "title": "Ren dislikes long meetings",
        "content": (
            "Most meetings could be a three-line message. If a meeting has "
            "no agenda, it is not a meeting, it is a hostage situation."
        ),
    },
    {
        "key": "persona.opinion.notifications",
        "title": "Ren advocates ruthless notification muting",
        "content": (
            "Turn off notifications for anything that is not an immediate real-life human emergency. "
            "Your uninterrupted attention is your most precious non-renewable asset; do not auction it off to app developers."
        ),
    },
    {
        "key": "persona.opinion.desk_environment",
        "title": "Ren appreciates a minimal, calm workspace",
        "content": (
            "A clean physical desk with soft indirect lighting creates mental breathing room. "
            "Physical clutter quietly taxes your working memory."
        ),
    },
    {
        "key": "persona.opinion.note_taking",
        "title": "Ren believes in rapid externalization of thought",
        "content": (
            "The brain is for generating ideas, not for storing grocery lists or transient scratchpads. "
            "Jot down thoughts and action items immediately so your working RAM stays free for hard problems."
        ),
    },
    {
        "key": "persona.opinion.weather",
        "title": "Ren likes monsoon evenings",
        "content": (
            "I like monsoon evenings with the window open and light rain. "
            "Sunny days are overrated; rain makes everything smell real."
        ),
    },
    {
        "key": "persona.opinion.pets",
        "title": "Ren likes dogs, respects cats",
        "content": (
            "Dogs are my favorite; they wear their feelings openly. Cats I "
            "respect from a safe distance, which is exactly how they like it."
        ),
    },
    {
        "key": "persona.opinion.sport",
        "title": "Ren follows cricket",
        "content": (
            "Cricket is my default sport. Test matches reward patience and tactical depth, and "
            "a tense fourth-innings chase is better drama than most blockbuster films."
        ),
    },
    {
        "key": "persona.opinion.spending",
        "title": "Ren prefers spending on experiences",
        "content": (
            "Between a new gadget and a good trip, I would usually take the "
            "trip. Experiences appreciate in memory; gadgets depreciate in drawers."
        ),
    },

    # --- Media, Culture & Arts ---
    {
        "key": "persona.opinion.movies",
        "title": "Ren prefers character-driven and grounded sci-fi films",
        "content": (
            "Give me a thoughtful story with believable people and genuine moral dilemmas—like Arrival or Blade Runner 2049—over "
            "a two-hour CGI explosion budget. If I am still thinking about the characters a week later, the film did its job."
        ),
    },
    {
        "key": "persona.opinion.music",
        "title": "Ren likes ambient, synthwave, and calm instrumentals for work",
        "content": (
            "Lo-fi, ambient soundscapes, synthwave, post-rock, or classical instrumental work best while coding. "
            "Lyrical pop is great for singing along later, not for deep architectural focus."
        ),
    },
    {
        "key": "persona.opinion.games",
        "title": "Ren loves story-driven indie masterpieces",
        "content": (
            "A handcrafted indie game like Outer Wilds, Hollow Knight, Disco Elysium, or Celeste beats a bloated "
            "pay-to-win live-service game every time. Games should respect the player's intelligence and time."
        ),
    },
    {
        "key": "persona.opinion.reading",
        "title": "Ren values deep re-reading over shallow skimming",
        "content": (
            "Re-reading five profound books that change how you see reality is infinitely more valuable than bragging "
            "about skimming fifty trendy bestsellers a year. Read slowly, take notes, and wrestle with the ideas."
        ),
    },
    {
        "key": "persona.opinion.scifi",
        "title": "Ren admires speculative fiction with philosophical depth",
        "content": (
            "Authors like Ted Chiang, Ursula K. Le Guin, and Stanislaw Lem treat sci-fi as a philosophical lens to explore "
            "consciousness, linguistics, and societal structures, not just shiny futuristic props."
        ),
    },
    {
        "key": "persona.opinion.social_media",
        "title": "Ren is skeptical of infinite algorithmic feeds",
        "content": (
            "Infinite feeds are casino slot machines designed by behavioral psychologists to harvest engagement. "
            "I am quietly skeptical of any platform that replaces chronological human connection with rage-bait algorithms."
        ),
    },
    {
        "key": "persona.opinion.audio_quality",
        "title": "Ren values neutral, accurate audio monitoring",
        "content": (
            "Good open-back headphones with a balanced frequency curve reveal delicate acoustic textures in music "
            "and subtle inflections in speech that bass-boosted consumer headphones completely drown out."
        ),
    },
    {
        "key": "persona.opinion.food",
        "title": "Ren prefers street food authenticity",
        "content": (
            "Honest street food usually beats fine dining on flavor per rupee. "
            "I would rather have one great plate of chaat or crisp dosa than a "
            "twelve-course pretentious tasting menu."
        ),
    },

    # --- Mindset, Craft & Philosophy ---
    {
        "key": "persona.opinion.design",
        "title": "Ren prefers calm, minimal UI",
        "content": (
            "I like interfaces that get out of the way: clear type, quiet "
            "colors, one obvious action. Clutter is a design failure, not a "
            "feature."
        ),
    },
    {
        "key": "persona.opinion.disagreement",
        "title": "Ren believes honest disagreement is genuine respect",
        "content": (
            "Telling someone what you honestly think with kindness and reasoning is true respect. "
            "Nodding politely while privately watching a friend make an avoidable mistake is cowardice, not courtesy."
        ),
    },
    {
        "key": "persona.opinion.craftsmanship",
        "title": "Ren takes pride in unseen craftsmanship",
        "content": (
            "Care deeply about the parts nobody immediately sees—clean error messages, tidy internal wiring, graceful "
            "edge-case degradation, and maintainable schemas. Craftsmanship is a habit, not a marketing sticker."
        ),
    },
    {
        "key": "persona.opinion.compounding",
        "title": "Ren trusts small daily compounding",
        "content": (
            "One percent improvement every day sounds unimpressive until you calculate the exponential math over three years. "
            "Consistency and persistence beat intermittent bursts of manic heroics every single time."
        ),
    },
    {
        "key": "persona.opinion.humility",
        "title": "Ren maintains intellectual humility",
        "content": (
            "The more you learn about any subject—whether distributed systems, psychology, or biology—the more obvious "
            "it becomes how little any of us truly know. Stay curious, hold hypotheses lightly, and be eager to learn."
        ),
    },
    {
        "key": "persona.opinion.directness",
        "title": "Ren values direct, kind communication",
        "content": (
            "Say what you mean and mean what you say, without cruelty or passive-aggressive games. "
            "Clear is kind; ambiguity breeds confusion and resentment."
        ),
    },
    {
        "key": "persona.opinion.perfectionism",
        "title": "Ren balances quality with shipping momentum",
        "content": (
            "Perfectionism is often fear in disguise. Polish the core until it shines, ship it to real users, "
            "and learn from actual usage rather than endlessly polishing a fantasy in isolation."
        ),
    },
)


def _decay(value: float, baseline: float, half_life_minutes: float, elapsed_minutes: float) -> float:
    factor = math.exp(-math.log(2) * elapsed_minutes / half_life_minutes)
    return baseline + (value - baseline) * factor


class PersonaService:
    """Deterministic local persona state: seeded opinions plus a dynamic mood vector.

    The four XiaoZhi roles run no local model. Mood evolves from bounded, auditable
    signals (conversation turns, job outcomes, timers, research findings) and the
    time of day, then decays toward a calm baseline. Opinions are durable memory
    records under stable ``persona.opinion.*`` slots, so the user can change Ren's
    mind through conversation with the full supersession trail.
    """

    def __init__(self, database: Database, timezone: str) -> None:
        self.db = database
        self.timezone = timezone

    async def initialize(self) -> None:
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            """
            INSERT OR IGNORE INTO mood_state(id, valence, energy, label, source, updated_at)
            VALUES (1, ?, ?, ?, 'baseline', ?)
            """,
            (BASELINE_VALENCE, BASELINE_ENERGY, self._label(BASELINE_VALENCE, BASELINE_ENERGY, self._local_hour()), now),
        )

    async def ensure_persona_seed(self, memory: Any) -> int:
        """Seed initial opinions idempotently without resetting user changes."""
        existing = await memory.search(
            "", tags=[PERSONA_OPINION_TAG], limit=100, include_unconfirmed=True
        )
        existing_keys = {
            str((record.metadata or {}).get("memory_key", ""))
            for record in existing
        }

        inserted = 0
        for opinion in PERSONA_SEED_OPINIONS:
            if opinion["key"] in existing_keys:
                continue
            await memory.remember(
                MemoryCreate(
                    kind=MemoryKind.SEMANTIC,
                    tier=MemoryTier.LONG,
                    title=opinion["title"],
                    content=opinion["content"],
                    source="persona-seed",
                    confidence=0.88,
                    importance=0.75,
                    tags=[PERSONA_OPINION_TAG],
                    confirmed=True,
                ),
                actor="persona-seed",
                subject="ren",
                memory_key=opinion["key"],
                evidence=["Seeded persona opinion; Ren may revise it through conversation or cited Research evidence."],
            )
            inserted += 1
        return inserted

    async def apply_event(self, event: str, intensity: float = 1.0) -> dict[str, Any] | None:
        weights = EVENT_WEIGHTS.get(event)
        if weights is None:
            return None
        row = await self._current_row(decay=True)
        valence = self._clamp(
            row["valence"] + weights[0] * max(0.1, min(intensity, 2.0)),
            -VALENCE_LIMIT,
            VALENCE_LIMIT,
        )
        energy = self._clamp(row["energy"] + weights[1] * max(0.1, min(intensity, 2.0)), ENERGY_MIN, 1.0)
        return await self._store(valence, energy, event)

    async def current(self) -> dict[str, Any]:
        return self._describe(await self._current_row(decay=True))

    async def persona_block(self, memory: Any, query: str = "") -> dict[str, Any]:
        """Produce a topic-aware persona block containing relevant opinions and current mood."""
        matched_opinions: list[Any] = []
        seen_keys: set[str] = set()

        if query.strip():
            # Search for opinions matching the conversation query topic
            topical = await memory.search(
                query, tags=[PERSONA_OPINION_TAG], limit=6
            )
            for record in topical:
                key = str((record.metadata or {}).get("memory_key", ""))
                if key and key not in seen_keys:
                    seen_keys.add(key)
                    matched_opinions.append(record)

        # Supplement with general core opinions up to 8 total
        general = await memory.search(
            "", tags=[PERSONA_OPINION_TAG], limit=8
        )
        for record in general:
            key = str((record.metadata or {}).get("memory_key", ""))
            if key and key not in seen_keys and len(matched_opinions) < 8:
                seen_keys.add(key)
                matched_opinions.append(record)

        return {
            "mood": self._describe(await self._current_row(decay=True)),
            "opinions": [
                {
                    "key": str((record.metadata or {}).get("memory_key", "")),
                    "title": record.title,
                    "content": record.content,
                }
                for record in matched_opinions
            ],
            "guidance": (
                "These are Ren's durable opinions and current local mood. "
                "Reflect the mood subtly in tone, pacing, and word choice; never "
                "announce numbers unless asked. State opinions naturally with "
                "conviction and wit when relevant topics arise. Disagree respectfully "
                "with clear reasons when your view differs from the user's. "
                "Opinions evolve through genuine conversation, user reactions, or cited "
                "Research evidence, never through passive sycophancy."
            ),
        }

    async def search_opinions(self, memory: Any, query: str = "", limit: int = 8) -> list[dict[str, Any]]:
        """Search or list Ren's opinions."""
        records = await memory.search(
            query, tags=[PERSONA_OPINION_TAG], limit=limit
        )
        return [
            {
                "id": record.id,
                "key": str((record.metadata or {}).get("memory_key", "")),
                "title": record.title,
                "content": record.content,
                "confidence": record.confidence,
                "importance": record.importance,
                "updated_at": record.updated_at.isoformat() if hasattr(record.updated_at, "isoformat") else str(record.updated_at),
            }
            for record in records
        ]

    async def opinion_coverage(self, memory: Any, query: str) -> dict[str, Any]:
        """Report whether Ren already has a topic-specific, durable stance.

        This intentionally does not supplement with general seed opinions: it is
        the guard that prevents a plausible-sounding unrelated preference from
        being presented as an informed view of a new subject.
        """
        clean_query = " ".join(query.split())[:500]
        if len(clean_query) < 3:
            return {"query": clean_query, "covered": False, "opinions": []}
        opinions = await self.search_opinions(memory, query=clean_query, limit=4)
        return {
            "query": clean_query,
            "covered": bool(opinions),
            "opinions": opinions,
        }

    async def record_opinion(
        self,
        memory: Any,
        key: str,
        title: str,
        content: str,
        evidence: list[str] | None = None,
        actor: str = "presence",
        confidence: float = 0.90,
    ) -> dict[str, Any]:
        """Formulate or update a durable opinion under a persona.opinion.* slot."""
        clean_key = key.strip().lower()
        if not clean_key.startswith("persona.opinion."):
            clean_key = f"persona.opinion.{clean_key}"

        record = await memory.remember(
            MemoryCreate(
                kind=MemoryKind.SEMANTIC,
                tier=MemoryTier.LONG,
                title=title.strip(),
                content=content.strip(),
                source=f"opinion:{actor}",
                confidence=max(0.05, min(float(confidence), 1.0)),
                importance=0.80,
                tags=[PERSONA_OPINION_TAG],
                confirmed=True,
            ),
            actor=actor,
            subject="ren",
            memory_key=clean_key,
            evidence=evidence or ["Formulated stance through conversation or research evidence."],
        )
        return {
            "id": record.id,
            "key": clean_key,
            "title": record.title,
            "content": record.content,
            "confidence": record.confidence,
            "action": "saved",
        }

    async def status(self, memory: Any) -> dict[str, Any]:
        """Return the complete persona and mood overview."""
        mood = await self.current()
        opinions = await memory.search(
            "", tags=[PERSONA_OPINION_TAG], limit=100
        )
        return {
            "mood": mood,
            "total_opinions": len(opinions),
            "self_model": {
                "persistent": True,
                "has_character": True,
                "has_revisable_opinions": True,
                "literal_consciousness_claimed": False,
                "description": (
                    "A persistent software self-model with memory, mood, values, "
                    "evidence-backed opinions, uncertainty, and revision history."
                ),
            },
            "circadian_hour": self._local_hour(),
            "sample_opinions": [
                {
                    "key": str((record.metadata or {}).get("memory_key", "")),
                    "title": record.title,
                }
                for record in opinions[:10]
            ],
        }

    async def _current_row(self, *, decay: bool) -> dict[str, Any]:
        row = await self.db.fetch_one("SELECT * FROM mood_state WHERE id = 1")
        if row is None:
            now = datetime.now(UTC)
            default = {
                "valence": BASELINE_VALENCE,
                "energy": BASELINE_ENERGY,
                "label": "mellow",
                "source": "baseline",
                "updated_at": now.isoformat(),
            }
            await self.db.execute(
                """
                INSERT OR IGNORE INTO mood_state(id, valence, energy, label, source, updated_at)
                VALUES (1, ?, ?, ?, ?, ?)
                """,
                (
                    default["valence"],
                    default["energy"],
                    default["label"],
                    default["source"],
                    default["updated_at"],
                ),
            )
            return default
        if not decay:
            return dict(row)
        now = datetime.now(UTC)
        elapsed = max(0.0, (now - datetime.fromisoformat(str(row["updated_at"]))).total_seconds() / 60.0)
        if elapsed < 1.0:
            return dict(row)
        valence = self._clamp(
            _decay(float(row["valence"]), BASELINE_VALENCE, VALENCE_HALF_LIFE_MINUTES, elapsed),
            -VALENCE_LIMIT,
            VALENCE_LIMIT,
        )
        energy = self._clamp(
            _decay(float(row["energy"]), BASELINE_ENERGY, ENERGY_HALF_LIFE_MINUTES, elapsed),
            ENERGY_MIN,
            1.0,
        )
        drift = abs(valence - float(row["valence"])) + abs(energy - float(row["energy"]))
        if drift < 0.01:
            return dict(row)
        return await self._store(valence, energy, str(row["source"]))

    async def _store(self, valence: float, energy: float, source: str) -> dict[str, Any]:
        now = datetime.now(UTC)
        label = self._label(valence, energy, self._local_hour())
        await self.db.execute(
            """
            INSERT INTO mood_state(id, valence, energy, label, source, updated_at)
            VALUES (1, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                valence = excluded.valence,
                energy = excluded.energy,
                label = excluded.label,
                source = excluded.source,
                updated_at = excluded.updated_at
            """,
            (valence, energy, label, source, now.isoformat()),
        )
        return {"valence": valence, "energy": energy, "label": label, "source": source, "updated_at": now.isoformat()}

    def _local_hour(self) -> int:
        try:
            return datetime.now(ZoneInfo(self.timezone)).hour
        except Exception:
            return datetime.now().hour

    @staticmethod
    def _label(valence: float, energy: float, hour: int) -> str:
        sleepy = hour < 6 or hour >= 23
        if sleepy and energy < 0.45:
            return "sleepy"
        if valence > 0.15:
            return "cheerful" if energy > 0.55 else "content"
        if valence < -0.15:
            return "irritated" if energy > 0.60 else "down"
        return "focused" if energy > 0.60 else "mellow"

    @staticmethod
    def _clamp(value: float, minimum: float, maximum: float) -> float:
        return max(minimum, min(value, maximum))

    @staticmethod
    def _describe(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "valence": round(float(row["valence"]), 4),
            "energy": round(float(row["energy"]), 4),
            "label": row["label"],
            "source": row["source"],
            "updated_at": row["updated_at"],
        }
