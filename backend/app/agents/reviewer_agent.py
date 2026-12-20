"""Reviewer Agent that evaluates ResearchReport and StudyNotes quality deterministically."""

import re
from dataclasses import dataclass

from app.agents.base import BaseReviewerProvider
from app.agents.models import (
    DEFAULT_VERIFICATION_DISCLAIMER,
    AgentRole,
    InvalidReviewInputError,
    ResearchReport,
    ResearchSection,
    ReviewCategory,
    ReviewGenerationError,
    ReviewIssue,
    ReviewReport,
    ReviewSuggestion,
    StudyNotes,
    StudySection,
    WritingStyle,
    validate_question_text,
)

MAX_FOCUS_LENGTH = 1000

_STOPWORDS: frozenset[str] = frozenset(
    {
        "about",
        "and",
        "are",
        "basics",
        "brief",
        "can",
        "check",
        "create",
        "detailed",
        "does",
        "draft",
        "explain",
        "for",
        "from",
        "guide",
        "how",
        "into",
        "notes",
        "overview",
        "please",
        "research",
        "review",
        "short",
        "study",
        "summarize",
        "summary",
        "that",
        "the",
        "these",
        "this",
        "what",
        "why",
        "with",
        "write",
        "your",
    }
)

_GENERIC_HEADINGS: frozenset[str] = frozenset(
    {"general", "misc", "miscellaneous", "notes", "other", "section", "section 1", "section 2", "stuff"}
)

_VAGUE_PHRASE_PATTERN = re.compile(
    r"\b(?:etc|stuff|things|maybe|kind of|sort of|somehow|whatever)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _NormalizedReviewTarget:
    """Unified internal view of either a ResearchReport or StudyNotes object."""

    target_type: str
    title: str
    question: str
    summary_text: str
    sections: list[tuple[str, list[str], str]]
    takeaways: list[str]
    conclusion: str
    style: WritingStyle | None = None


def _tokenize_meaningful_words(text: str) -> set[str]:
    """Extract lowercased alphanumeric topic words excluding common stopwords."""
    words = re.findall(r"[a-z0-9]{3,}", text.lower())
    return {word for word in words if word not in _STOPWORDS}


def _jaccard_similarity(words_a: set[str], words_b: set[str]) -> float:
    """Compute word-set overlap ratio between two texts."""
    if not words_a or not words_b:
        return 0.0
    return len(words_a & words_b) / len(words_a | words_b)


def _normalize_target(target: ResearchReport | StudyNotes) -> _NormalizedReviewTarget:
    """Normalize ResearchReport or StudyNotes into one consistent structure."""
    if isinstance(target, ResearchReport):
        return _NormalizedReviewTarget(
            target_type="ResearchReport",
            title=target.title.strip(),
            question=target.question.strip(),
            summary_text=target.request_summary.strip(),
            sections=[
                (section.heading.strip(), [p.strip() for p in section.key_points if p.strip()], "")
                for section in target.sections
            ],
            takeaways=[],
            conclusion=target.conclusion.strip(),
            style=None,
        )

    return _NormalizedReviewTarget(
        target_type="StudyNotes",
        title=target.title.strip(),
        question=target.question.strip(),
        summary_text=target.overview.strip(),
        sections=[
            (
                section.heading.strip(),
                [p.strip() for p in section.key_points if p.strip()],
                section.detailed_explanation.strip(),
            )
            for section in target.sections
        ],
        takeaways=[item.strip() for item in target.takeaways if item.strip()],
        conclusion=target.conclusion.strip(),
        style=target.style,
    )


def _parse_review_target(task: str, context: str) -> ResearchReport | StudyNotes:
    """Parse Markdown or plain-text context from ResearchAgent/WriterAgent into a typed model."""
    raw_lines = context.splitlines()
    first_heading = ""
    for raw in raw_lines:
        stripped = raw.strip()
        if stripped.startswith("# "):
            first_heading = stripped[2:].strip()
            break

    is_study_notes = any(
        marker in context
        for marker in (
            "(Summary Notes)",
            "(Detailed Study Guide)",
            "## Quick Overview",
            "## Review Takeaways",
            "## Key Takeaways",
            "### Key Points",
        )
    )

    if is_study_notes:
        style = WritingStyle.SUMMARY if "(Summary Notes)" in first_heading else WritingStyle.DETAILED
        clean_title = (
            first_heading.replace("(Summary Notes)", "")
            .replace("(Detailed Study Guide)", "")
            .strip()
            or f"Study Notes: {task}"
        )
        question = task
        overview_lines: list[str] = []
        takeaways: list[str] = []
        conclusion_lines: list[str] = []
        sections: list[StudySection] = []

        current_heading: str | None = None
        current_points: list[str] = []
        explanation_lines: list[str] = []
        mode = "header"

        def flush_study_section() -> None:
            nonlocal current_heading, current_points, explanation_lines
            if current_heading:
                points = list(current_points) or list(explanation_lines)
                if points:
                    sections.append(
                        StudySection(
                            heading=current_heading,
                            summary=f"Section covering {current_heading}.",
                            key_points=points,
                            detailed_explanation=" ".join(explanation_lines).strip(),
                        )
                    )
            current_heading = None
            current_points = []
            explanation_lines = []

        for raw in raw_lines:
            line = raw.strip()
            if not line or line.startswith("# "):
                continue
            if line.lower().startswith(("> **topic:**", "> **study question:**")):
                question = line.split(":**", 1)[1].strip() or task
                continue
            if line.startswith("> "):
                continue
            if line.startswith("## "):
                flush_study_section()
                heading_text = line[3:].strip()
                lower_h = heading_text.lower()
                if lower_h in ("overview", "quick overview"):
                    mode = "overview"
                elif lower_h in ("key takeaways", "review takeaways"):
                    mode = "takeaways"
                elif lower_h == "conclusion":
                    mode = "conclusion"
                elif lower_h == "key concepts":
                    mode = "concepts"
                else:
                    mode = "section"
                    current_heading = re.sub(r"^\d+\.\s*", "", heading_text).strip()
                continue
            if line.startswith("### "):
                sub = line[4:].strip()
                if sub.lower() == "key points":
                    continue
                if mode == "concepts" or current_heading is not None:
                    flush_study_section()
                    mode = "section"
                    current_heading = sub
                continue

            if mode == "overview":
                overview_lines.append(line)
            elif mode == "takeaways":
                takeaways.append(line[2:].strip() if line.startswith(("- ", "* ")) else line)
            elif mode == "conclusion":
                conclusion_lines.append(line[2:].strip() if line.startswith(("- ", "* ")) else line)
            elif current_heading is not None:
                if line.startswith(("- ", "* ")):
                    current_points.append(line[2:].strip())
                elif not line.lower().startswith("detailed breakdown of") and not line.lower().startswith("core focus:"):
                    explanation_lines.append(line)

        flush_study_section()

        if not sections:
            fallback_points = [
                " ".join((raw.strip()[2:] if raw.strip().startswith(("- ", "* ")) else raw.strip()).split())
                for raw in raw_lines
                if raw.strip() and not raw.strip().startswith(("#", ">"))
            ]
            if not fallback_points:
                raise InvalidReviewInputError("Study notes context contains no reviewable points.")
            sections = [
                StudySection(
                    heading="Study Notes Content",
                    summary="Parsed study points.",
                    key_points=fallback_points,
                )
            ]

        return StudyNotes(
            question=question,
            title=clean_title,
            style=style,
            overview=" ".join(overview_lines).strip(),
            sections=sections,
            takeaways=takeaways,
            conclusion=" ".join(conclusion_lines).strip(),
            markdown=context,
            mode="parsed_context",
        )

    title = first_heading or f"Draft Review: {task}"
    request_summary = ""
    sections_r: list[ResearchSection] = []
    conclusion_r: list[str] = []
    current_h: str | None = None
    current_pts: list[str] = []
    in_conclusion = False

    def flush_research_section() -> None:
        nonlocal current_h, current_pts
        if current_h and current_pts:
            sections_r.append(ResearchSection(heading=current_h, key_points=list(current_pts)))
        current_h = None
        current_pts = []

    for raw in raw_lines:
        line = raw.strip()
        if not line or line.startswith("# "):
            continue
        if line.lower().startswith("**request understanding:**"):
            request_summary = line.split(":**", 1)[1].strip()
            continue
        if line.startswith("## "):
            flush_research_section()
            heading_text = line[3:].strip()
            if heading_text.lower() == "conclusion":
                in_conclusion = True
            else:
                in_conclusion = False
                current_h = heading_text
            continue
        if in_conclusion:
            conclusion_r.append(line[2:].strip() if line.startswith(("- ", "* ")) else line)
            continue
        if line.startswith(("- ", "* ")):
            point = line[2:].strip()
            if point:
                if current_h is None:
                    current_h = "General Points"
                current_pts.append(point)
            continue
        if current_h is not None:
            current_pts.append(line)
        elif not request_summary:
            request_summary = line
        else:
            current_h = "General Points"
            current_pts.append(line)

    flush_research_section()

    if not sections_r:
        plain_points = [
            " ".join((raw.strip()[2:] if raw.strip().startswith(("- ", "* ")) else raw.strip()).split())
            for raw in raw_lines
            if raw.strip() and not raw.strip().startswith("#")
        ]
        if not plain_points:
            raise InvalidReviewInputError("Review context does not contain usable content.")
        sections_r = [ResearchSection(heading="General Points", key_points=plain_points)]

    return ResearchReport(
        question=task,
        title=title,
        request_summary=request_summary,
        sections=sections_r,
        conclusion=" ".join(conclusion_r).strip(),
        mode="parsed_context",
        model="local_deterministic",
    )


class LocalReviewerProvider:
    """Deterministic rule-based quality reviewer requiring no external API key."""

    mode = "local_deterministic"

    def _evaluate_clarity(
        self,
        content: _NormalizedReviewTarget,
        strengths: list[str],
        weaknesses: list[str],
        issues: list[ReviewIssue],
        suggestions: list[ReviewSuggestion],
    ) -> int:
        score = 20
        short_points: list[str] = []
        long_points: list[str] = []
        vague_hits: list[str] = []

        for heading, points, explanation in content.sections:
            for point in points:
                word_count = len(point.split())
                if word_count < 4:
                    short_points.append(heading)
                elif word_count > 45:
                    long_points.append(heading)
                if _VAGUE_PHRASE_PATTERN.search(point):
                    vague_hits.append(heading)
            if explanation and len(explanation.split()) > 120:
                long_points.append(f"{heading} explanation")

        if short_points:
            score -= min(8, 4 * len(short_points))
            weaknesses.append("Some bullet points are too brief to explain the concept clearly.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.CLARITY,
                    severity="medium",
                    message="One or more bullet points have fewer than 4 words and lack context.",
                    location=f"Section: {short_points[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.CLARITY,
                    action=f"Expand short bullet points in '{short_points[0]}' into complete, self-contained statements.",
                    priority="medium",
                )
            )

        if long_points:
            score -= min(6, 3 * len(long_points))
            weaknesses.append("Some points or paragraphs are overly long and harder to scan.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.CLARITY,
                    severity="low",
                    message="Long text blocks exceed recommended readable length.",
                    location=f"Section: {long_points[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.CLARITY,
                    action=f"Split long sentences in '{long_points[0]}' into concise bullet points.",
                    priority="low",
                )
            )

        if vague_hits:
            score -= min(6, 3 * len(vague_hits))
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.CLARITY,
                    severity="low",
                    message="Vague filler phrasing (e.g., 'etc.', 'stuff', 'things') reduces precision.",
                    location=f"Section: {vague_hits[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.CLARITY,
                    action=f"Replace vague wording in '{vague_hits[0]}' with concrete examples or terms.",
                    priority="medium",
                )
            )

        if score >= 18:
            strengths.append("Points are concise, readable, and easy for learners to scan.")
        return max(0, score)

    def _evaluate_completeness(
        self,
        content: _NormalizedReviewTarget,
        strengths: list[str],
        weaknesses: list[str],
        issues: list[ReviewIssue],
        suggestions: list[ReviewSuggestion],
    ) -> int:
        score = 20

        if len(content.summary_text) < 15:
            score -= 4
            weaknesses.append("The introduction/overview is missing or too short.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.COMPLETENESS,
                    severity="medium",
                    message="Overview or request summary is missing or under 15 characters.",
                    location="Overview",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.COMPLETENESS,
                    action="Add a 1-2 sentence overview explaining the goal and scope of the notes.",
                    priority="medium",
                )
            )

        if len(content.sections) < 2:
            score -= 5
            weaknesses.append("The content only covers a single section, limiting topic depth.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.COMPLETENESS,
                    severity="medium",
                    message="Only 1 section was provided; multi-part topics benefit from 2 or more sections.",
                    location="Document Structure",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.COMPLETENESS,
                    action="Break the topic into at least 2 distinct sections (e.g., Core Concepts and Examples).",
                    priority="high",
                )
            )

        thin_sections = [heading for heading, points, _ in content.sections if len(points) < 2]
        if thin_sections:
            score -= min(6, 3 * len(thin_sections))
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.COMPLETENESS,
                    severity="low",
                    message="Section has only 1 key point and could use supporting details.",
                    location=f"Section: {thin_sections[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.COMPLETENESS,
                    action=f"Add at least 1-2 more supporting points or examples under '{thin_sections[0]}'.",
                    priority="medium",
                )
            )

        if len(content.conclusion) < 15:
            score -= 5
            weaknesses.append("A clear concluding summary is missing or incomplete.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.COMPLETENESS,
                    severity="high",
                    message="Conclusion is missing or too brief to summarize key takeaways.",
                    location="Conclusion",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.COMPLETENESS,
                    action="Write a clear conclusion summarizing the main learning takeaways.",
                    priority="high",
                )
            )

        if content.style is WritingStyle.DETAILED:
            missing_explanations = [h for h, _, exp in content.sections if not exp]
            if missing_explanations or not content.takeaways:
                score -= 3
                suggestions.append(
                    ReviewSuggestion(
                        category=ReviewCategory.COMPLETENESS,
                        action="Include explanatory paragraphs and review takeaways for detailed study notes.",
                        priority="medium",
                    )
                )

        if score >= 18:
            strengths.append("Covers the topic thoroughly with overview, structured sections, and conclusion.")
        return max(0, score)

    def _evaluate_relevance(
        self,
        content: _NormalizedReviewTarget,
        focus: str,
        strengths: list[str],
        weaknesses: list[str],
        issues: list[ReviewIssue],
        suggestions: list[ReviewSuggestion],
    ) -> int:
        query_terms = _tokenize_meaningful_words(content.question)
        if not query_terms and focus:
            query_terms = _tokenize_meaningful_words(focus)

        if not query_terms:
            return 18

        body_parts = [content.title, content.summary_text, content.conclusion]
        for heading, points, explanation in content.sections:
            body_parts.extend([heading, explanation, *points])
        body_terms = _tokenize_meaningful_words(" ".join(body_parts))

        overlap_ratio = len(query_terms & body_terms) / len(query_terms)
        if overlap_ratio >= 0.6:
            strengths.append("Content directly addresses the core terms of the user's question.")
            return 20
        if overlap_ratio >= 0.3:
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.RELEVANCE,
                    action="Connect sections more explicitly back to all parts of the original question.",
                    priority="medium",
                )
            )
            return 14

        missing_terms = ", ".join(sorted(query_terms - body_terms)[:4])
        weaknesses.append("Content appears off-topic or misses key terms from the original question.")
        issues.append(
            ReviewIssue(
                category=ReviewCategory.RELEVANCE,
                severity="high",
                message=f"Low overlap with question keywords (missing focus on: {missing_terms}).",
                location="Overall Content",
            )
        )
        suggestions.append(
            ReviewSuggestion(
                category=ReviewCategory.RELEVANCE,
                action=f"Refocus the sections to directly answer the question, covering: {missing_terms}.",
                priority="high",
            )
        )
        return 6 if overlap_ratio > 0 else 4

    def _evaluate_repetition(
        self,
        content: _NormalizedReviewTarget,
        strengths: list[str],
        weaknesses: list[str],
        issues: list[ReviewIssue],
        suggestions: list[ReviewSuggestion],
    ) -> int:
        score = 20

        seen_headings: set[str] = set()
        duplicate_headings: list[str] = []
        seen_points: list[tuple[str, str, set[str]]] = []
        duplicate_points: list[str] = []

        for heading, points, _ in content.sections:
            norm_h = heading.lower()
            if norm_h in seen_headings:
                duplicate_headings.append(heading)
            seen_headings.add(norm_h)

            for point in points:
                norm_p = " ".join(point.lower().split())
                point_words = _tokenize_meaningful_words(point)
                is_repeat = False
                for _, prev_norm, prev_words in seen_points:
                    if norm_p == prev_norm or _jaccard_similarity(point_words, prev_words) >= 0.8:
                        is_repeat = True
                        break
                if is_repeat:
                    duplicate_points.append(heading)
                else:
                    seen_points.append((heading, norm_p, point_words))

        if duplicate_headings:
            score -= min(8, 4 * len(duplicate_headings))
            weaknesses.append("Repeated section headings reduce clarity and flow.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.REPETITION,
                    severity="medium",
                    message=f"Duplicate section heading '{duplicate_headings[0]}' appears multiple times.",
                    location=f"Section: {duplicate_headings[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.REPETITION,
                    action=f"Merge or rename duplicate sections named '{duplicate_headings[0]}'.",
                    priority="high",
                )
            )

        if duplicate_points:
            score -= min(10, 5 * len(duplicate_points))
            weaknesses.append("Repeated or nearly identical bullet points appear across the content.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.REPETITION,
                    severity="medium",
                    message="Duplicate or heavily overlapping key point detected.",
                    location=f"Section: {duplicate_points[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.REPETITION,
                    action=f"Remove or consolidate repeated points in '{duplicate_points[0]}'.",
                    priority="medium",
                )
            )

        if content.summary_text and content.conclusion:
            sim = _jaccard_similarity(
                _tokenize_meaningful_words(content.summary_text),
                _tokenize_meaningful_words(content.conclusion),
            )
            if content.summary_text.lower() == content.conclusion.lower() or sim >= 0.85:
                score -= 4
                issues.append(
                    ReviewIssue(
                        category=ReviewCategory.REPETITION,
                        severity="low",
                        message="Conclusion closely repeats the overview word-for-word.",
                        location="Conclusion",
                    )
                )
                suggestions.append(
                    ReviewSuggestion(
                        category=ReviewCategory.REPETITION,
                        action="Rewrite the conclusion as a fresh synthesis rather than repeating the overview.",
                        priority="low",
                    )
                )

        if score == 20:
            strengths.append("Free of duplicate headings or repetitive bullet points.")
        return max(0, score)

    def _evaluate_organization(
        self,
        content: _NormalizedReviewTarget,
        strengths: list[str],
        weaknesses: list[str],
        issues: list[ReviewIssue],
        suggestions: list[ReviewSuggestion],
    ) -> int:
        score = 20

        generic = [h for h, _, _ in content.sections if h.lower() in _GENERIC_HEADINGS or len(h) < 3]
        if generic:
            score -= min(8, 4 * len(generic))
            weaknesses.append("Generic or vague section headings make navigation harder.")
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.ORGANIZATION,
                    severity="medium",
                    message=f"Section heading '{generic[0]}' is too generic to describe its content.",
                    location=f"Section: {generic[0]}",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.ORGANIZATION,
                    action=f"Rename generic heading '{generic[0]}' to reflect the specific concept taught.",
                    priority="medium",
                )
            )

        point_counts = [len(points) for _, points, _ in content.sections]
        if len(point_counts) >= 2 and max(point_counts) - min(point_counts) >= 5:
            score -= 4
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.ORGANIZATION,
                    severity="low",
                    message="Section sizes are unbalanced (one section holds many more points than others).",
                    location="Section Balance",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.ORGANIZATION,
                    action="Balance section sizes by splitting overly dense sections or expanding smaller ones.",
                    priority="low",
                )
            )

        if len(content.title) < 5:
            score -= 4
            issues.append(
                ReviewIssue(
                    category=ReviewCategory.ORGANIZATION,
                    severity="medium",
                    message="Title is too short to summarize the document clearly.",
                    location="Title",
                )
            )
            suggestions.append(
                ReviewSuggestion(
                    category=ReviewCategory.ORGANIZATION,
                    action="Give the document a clear, descriptive title.",
                    priority="medium",
                )
            )

        if score >= 18:
            strengths.append("Well-organized structure with descriptive headings and balanced flow.")
        return max(0, score)

    def generate_review(
        self,
        target: ResearchReport | StudyNotes,
        focus: str = "",
    ) -> ReviewReport:
        """Evaluate clarity, completeness, relevance, repetition, and organization."""
        content = _normalize_target(target)
        strengths: list[str] = []
        weaknesses: list[str] = []
        issues: list[ReviewIssue] = []
        suggestions: list[ReviewSuggestion] = []

        category_scores: dict[ReviewCategory, int] = {
            ReviewCategory.CLARITY: self._evaluate_clarity(
                content, strengths, weaknesses, issues, suggestions
            ),
            ReviewCategory.COMPLETENESS: self._evaluate_completeness(
                content, strengths, weaknesses, issues, suggestions
            ),
            ReviewCategory.RELEVANCE: self._evaluate_relevance(
                content, focus, strengths, weaknesses, issues, suggestions
            ),
            ReviewCategory.REPETITION: self._evaluate_repetition(
                content, strengths, weaknesses, issues, suggestions
            ),
            ReviewCategory.ORGANIZATION: self._evaluate_organization(
                content, strengths, weaknesses, issues, suggestions
            ),
        }

        quality_score = max(0, min(100, sum(category_scores.values())))
        if not strengths and quality_score >= 50:
            strengths.append("Provides a readable foundation that can be refined with minor edits.")

        return ReviewReport(
            target_type=content.target_type,
            title=content.title,
            question=content.question,
            quality_score=quality_score,
            category_scores=category_scores,
            strengths=strengths,
            weaknesses=weaknesses,
            issues=issues,
            suggestions=suggestions,
            factual_accuracy_verified=False,
            verification_disclaimer=DEFAULT_VERIFICATION_DISCLAIMER,
            mode=self.mode,
        )


class ReviewerAgent:
    """Specialist agent that evaluates ResearchReport or StudyNotes quality."""

    role: AgentRole = AgentRole.REVIEWER
    description: str = (
        "Reviews research reports and study notes for clarity, completeness, relevance, "
        "repetition, and organization, providing a score and actionable feedback."
    )

    def __init__(self, provider: BaseReviewerProvider | None = None) -> None:
        selected_provider = provider if provider is not None else LocalReviewerProvider()
        if not isinstance(selected_provider, BaseReviewerProvider):
            raise TypeError(
                "provider must implement generate_review(target, focus='') -> ReviewReport."
            )
        self.provider: BaseReviewerProvider = selected_provider

    def validate_target(self, target: ResearchReport | StudyNotes) -> ResearchReport | StudyNotes:
        """Validate that target is a non-empty ResearchReport or StudyNotes."""
        if not isinstance(target, (ResearchReport, StudyNotes)):
            raise InvalidReviewInputError(
                "ReviewerAgent accepts only ResearchReport or StudyNotes instances."
            )
        if not target.title.strip() or not target.question.strip():
            raise InvalidReviewInputError("Reviewed content must include a non-empty title and question.")
        if not target.sections:
            raise InvalidReviewInputError("Reviewed content must include at least one section.")

        for section in target.sections:
            if not section.heading.strip() or not any(p.strip() for p in section.key_points):
                raise InvalidReviewInputError(
                    "Each section in reviewed content must have a heading and at least one key point."
                )

        return target

    def validate_focus(self, focus: str) -> str:
        """Validate optional review focus instructions."""
        if not isinstance(focus, str):
            raise InvalidReviewInputError("Review focus must be a text string.")
        normalized = " ".join(focus.split())
        if len(normalized) > MAX_FOCUS_LENGTH:
            raise InvalidReviewInputError(
                f"Review focus is too long. Please keep it under {MAX_FOCUS_LENGTH} characters."
            )
        return normalized

    def review(
        self,
        target: ResearchReport | StudyNotes,
        focus: str = "",
    ) -> ReviewReport:
        """Review a ResearchReport or StudyNotes and return a structured ReviewReport."""
        validated_target = self.validate_target(target)
        cleaned_focus = self.validate_focus(focus)

        try:
            report = self.provider.generate_review(validated_target, focus=cleaned_focus)
        except (InvalidReviewInputError, ReviewGenerationError):
            raise
        except Exception as exc:
            raise ReviewGenerationError("Failed to generate review report.") from exc

        if not isinstance(report, ReviewReport):
            raise ReviewGenerationError("Reviewer provider returned an invalid ReviewReport.")
        if not (0 <= report.quality_score <= 100):
            raise ReviewGenerationError("ReviewReport quality_score must be between 0 and 100.")
        if set(report.category_scores.keys()) != set(ReviewCategory):
            raise ReviewGenerationError("ReviewReport must score all 5 review categories.")
        if not report.verification_disclaimer.strip():
            raise ReviewGenerationError("ReviewReport must include a verification disclaimer.")

        return report

    def review_markdown(
        self,
        target: ResearchReport | StudyNotes,
        focus: str = "",
    ) -> str:
        """Review a ResearchReport or StudyNotes and render the feedback as Markdown."""
        return self.review(target, focus=focus).to_markdown()

    def run(self, task: str, context: str = "") -> str:
        """Execute a Team Manager workflow step on Markdown or text in context."""
        cleaned_task = validate_question_text(task)
        if not isinstance(context, str) or not context.strip():
            raise InvalidReviewInputError(
                "ReviewerAgent.run requires research report or study notes content in context."
            )

        parsed_target = _parse_review_target(cleaned_task, context)
        return self.review_markdown(parsed_target, focus=cleaned_task)
