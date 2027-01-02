"""Post-v1 career preparation helpers: resume tailoring and interview prep (Issue #19)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from app.models import CandidateProfile, CompanyBriefing, Job, JobEvaluation


class ResumeTailoringResult(BaseModel):
    """PII-free resume tailoring suggestions grounded in structured profile & job text."""

    job_id: str
    job_title: str
    company_name: str
    highlighted_skills: list[str] = Field(default_factory=list)
    keywords_to_add: list[str] = Field(default_factory=list)
    suggested_bullet_focus: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class InterviewPrepResult(BaseModel):
    """Interview preparation topics and company questions grounded in verified briefing facts."""

    job_id: str
    job_title: str
    company_name: str
    technical_topics: list[str] = Field(default_factory=list)
    questions_for_company: list[str] = Field(default_factory=list)
    red_flag_checks: list[str] = Field(default_factory=list)
    verified_briefing_facts_used: int = 0


def _as_str_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, str) and v.strip()]


def generate_resume_tailoring(
    *,
    job: Job,
    company_name: str,
    profile: CandidateProfile,
    evaluation: JobEvaluation | None,
) -> ResumeTailoringResult:
    """Generate PII-free resume tailoring suggestions using strictly structured profile fields."""
    skills_data = profile.skills_json if isinstance(profile.skills_json, dict) else {}
    core_skills = _as_str_list(skills_data.get("core_skills"))
    secondary_skills = _as_str_list(skills_data.get("secondary_skills"))
    all_skills = [*core_skills, *secondary_skills]

    haystack = f"{job.title}\n{job.description_md}".lower()
    highlighted = [s for s in all_skills if s.lower() in haystack]

    analysis = (
        evaluation.analysis_json
        if evaluation and isinstance(evaluation.analysis_json, dict)
        else {}
    )
    skill_gaps = _as_str_list(analysis.get("skill_gaps"))
    red_flags = _as_str_list(analysis.get("red_flags"))

    bullets: list[str] = []
    if highlighted:
        bullets.append(
            f"Destacar experiência mensurável com {', '.join(highlighted[:5])} "
            f"nos projetos mais recentes."
        )
    if job.remote_type in {"remote", "hybrid"}:
        bullets.append(
            f"Evidenciar autonomia, documentação assíncrona e entregas em regime {job.remote_type}."
        )
    if skill_gaps:
        bullets.append(
            "Endereçar experiência correlata ou curva de aprendizado para: "
            f"{', '.join(skill_gaps[:3])}."
        )
    if not bullets:
        bullets.append(
            f"Alinhar resumo profissional aos requisitos principais da vaga '{job.title}'."
        )

    return ResumeTailoringResult(
        job_id=job.id,
        job_title=job.title,
        company_name=company_name,
        highlighted_skills=highlighted,
        keywords_to_add=skill_gaps,
        suggested_bullet_focus=bullets,
        warnings=red_flags,
    )


def generate_interview_prep(
    *,
    job: Job,
    company_name: str,
    evaluation: JobEvaluation | None,
    briefing: CompanyBriefing | None,
) -> InterviewPrepResult:
    """Generate interview prep topics and verified company questions."""
    analysis = (
        evaluation.analysis_json
        if evaluation and isinstance(evaluation.analysis_json, dict)
        else {}
    )
    match_reasons = _as_str_list(analysis.get("match_reasons") or analysis.get("strengths"))
    skill_gaps = _as_str_list(analysis.get("skill_gaps"))
    red_flags = _as_str_list(analysis.get("red_flags"))

    technical_topics: list[str] = []
    if match_reasons:
        technical_topics.append(f"Aprofundar casos reais em: {match_reasons[0]}")
    for gap in skill_gaps[:4]:
        technical_topics.append(f"Revisar fundamentos e trade-offs de: {gap}")
    if not technical_topics:
        technical_topics.append(f"Arquitetura, testes e observabilidade aplicados a {job.title}.")

    questions: list[str] = []
    verified_facts_used = 0
    briefing_json = (
        briefing.briefing_json
        if briefing and isinstance(briefing.briefing_json, dict)
        else {}
    )

    if briefing is not None:
        verified_facts_used = int(briefing.verified_claims or 0)
        for sec_key, label in (
            ("remote_policy", "política de trabalho remoto/híbrido"),
            ("engineering_culture", "rituais e cultura de engenharia"),
            ("funding", "estágio financeiro e runway"),
        ):
            sec = briefing_json.get(sec_key)
            conf = sec.get("confidence_level") if isinstance(sec, dict) else None
            if sec is None or str(conf).lower() == "low":
                questions.append(
                    f"Como a {company_name} opera hoje em relação a {label}?"
                )
    else:
        questions.append(
            f"Qual é a estrutura atual do time de engenharia e o modelo de trabalho "
            f"na {company_name}?"
        )

    if not questions:
        questions.append(
            f"Quais são os principais desafios técnicos dos próximos 6 meses na {company_name}?"
        )

    return InterviewPrepResult(
        job_id=job.id,
        job_title=job.title,
        company_name=company_name,
        technical_topics=technical_topics,
        questions_for_company=questions,
        red_flag_checks=red_flags,
        verified_briefing_facts_used=verified_facts_used,
    )
