from datetime import date, datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import models, schemas
from app.text import strip_control_chars


def list_projects(db: Session) -> list[models.Project]:
    return db.query(models.Project).order_by(models.Project.created_at.desc()).all()


def count_contributors(db: Session, project_id: int) -> int:
    return (
        db.query(func.count(func.distinct(models.TimeEntry.account_id)))
        .filter(models.TimeEntry.project_id == project_id)
        .scalar()
        or 0
    )


def get_project(db: Session, project_id: int) -> models.Project | None:
    return db.get(models.Project, project_id)


def get_project_by_name(db: Session, name: str) -> models.Project | None:
    return db.query(models.Project).filter(models.Project.name == name).first()


DEFAULT_TEAM_ROLES = ["Product Owner", "Gestion de projet", "Développeur"]


def create_project(
    db: Session, project: schemas.ProjectCreate, created_by_account_id: int | None = None
) -> models.Project:
    db_project = models.Project(
        name=project.name.strip(),
        description=project.description,
        created_by_account_id=created_by_account_id,
    )
    db.add(db_project)
    db.flush()
    for role_name in DEFAULT_TEAM_ROLES:
        db.add(models.TeamRole(project_id=db_project.id, name=role_name))
    db.commit()
    db.refresh(db_project)
    return db_project


def update_project(db: Session, db_project: models.Project, project: schemas.ProjectCreate) -> models.Project:
    db_project.name = project.name.strip()
    db_project.description = project.description
    db.commit()
    db.refresh(db_project)
    return db_project


def delete_project(db: Session, db_project: models.Project) -> None:
    db.delete(db_project)
    db.commit()


def link_github_repo(db: Session, db_project: models.Project, repo: str) -> models.Project:
    if (db_project.github_repo or "").lower() != repo.lower():
        # Les issues de l'ancien dépôt n'ont plus de sens (liste, burndown) et
        # la limite de fréquence ne doit pas bloquer la première synchro du nouveau.
        db.query(models.GithubIssue).filter(models.GithubIssue.project_id == db_project.id).delete()
        db_project.github_last_synced_at = None
    db_project.github_repo = repo
    db.commit()
    db.refresh(db_project)
    return db_project


def list_projects_with_github_repo(db: Session) -> list[models.Project]:
    return db.query(models.Project).filter(models.Project.github_repo.isnot(None)).all()


def list_github_issues(db: Session, project_id: int) -> list[models.GithubIssue]:
    return (
        db.query(models.GithubIssue)
        .filter(models.GithubIssue.project_id == project_id)
        .order_by(models.GithubIssue.number.desc())
        .all()
    )


def get_github_issue(db: Session, project_id: int, issue_id: int) -> models.GithubIssue | None:
    return (
        db.query(models.GithubIssue)
        .filter(models.GithubIssue.project_id == project_id, models.GithubIssue.id == issue_id)
        .first()
    )


def set_issue_closed_on_override(db: Session, db_issue: models.GithubIssue, closed_on: date | None) -> None:
    db_issue.closed_on_override = closed_on
    db.commit()
    db.refresh(db_issue)


def list_visible_github_issues(db: Session, db_project: models.Project) -> list[models.GithubIssue]:
    issues = list_github_issues(db, db_project.id)
    label_filter = set(db_project.github_label_filter)
    if label_filter:
        return [issue for issue in issues if label_filter & set(issue.labels)]
    return [issue for issue in issues if issue.state == "open"]


def set_github_label_filter(db: Session, db_project: models.Project, labels: list[str]) -> models.Project:
    cleaned = [label.strip() for label in labels if label.strip()]
    db_project.github_label_filter_raw = ",".join(cleaned)
    db.commit()
    db.refresh(db_project)
    return db_project


def replace_github_issues(db: Session, db_project: models.Project, issues: list[dict]) -> None:
    existing = {
        issue.number: issue
        for issue in db.query(models.GithubIssue).filter(models.GithubIssue.project_id == db_project.id)
    }
    synced_at = datetime.utcnow()

    for payload in issues:
        number = payload["number"]
        # Colonne VARCHAR(500) : tronquée plutôt que de faire échouer toute la synchro.
        labels_raw = ",".join(label["name"] for label in payload.get("labels", []))[:500]
        db_issue = existing.pop(number, None)
        if db_issue is None:
            db_issue = models.GithubIssue(project_id=db_project.id, number=number)
            db.add(db_issue)
        db_issue.title = strip_control_chars(payload["title"])[:500]
        db_issue.state = payload["state"]
        db_issue.labels_raw = labels_raw
        # Rendue telle quelle dans des liens <a href> : on n'accepte qu'une URL
        # GitHub en https (jamais un "javascript:" ou un autre domaine).
        url = payload.get("html_url") or ""
        if not url.startswith("https://github.com/"):
            url = f"https://github.com/{db_project.github_repo}/issues/{number}"
        db_issue.url = url[:500]
        db_issue.synced_at = synced_at
        db_issue.story_points = payload.get("story_points")
        db_issue.iteration = strip_control_chars(payload.get("iteration") or "")[:120] or None
        closed_at_raw = payload.get("closed_at")
        db_issue.closed_at = datetime.fromisoformat(closed_at_raw.replace("Z", "+00:00")) if closed_at_raw else None

    for stale_issue in existing.values():
        db.delete(stale_issue)

    db_project.github_last_synced_at = synced_at
    db.commit()


def list_sprints(db: Session, project_id: int) -> list[models.Sprint]:
    return (
        db.query(models.Sprint)
        .filter(models.Sprint.project_id == project_id)
        .order_by(models.Sprint.start_date.desc())
        .all()
    )


def get_sprint(db: Session, project_id: int, sprint_id: int) -> models.Sprint | None:
    return (
        db.query(models.Sprint)
        .filter(models.Sprint.project_id == project_id, models.Sprint.id == sprint_id)
        .first()
    )


def find_overlapping_sprint(
    db: Session, project_id: int, start_date, end_date, exclude_id: int | None = None
) -> models.Sprint | None:
    query = db.query(models.Sprint).filter(
        models.Sprint.project_id == project_id,
        models.Sprint.start_date <= end_date,
        models.Sprint.end_date >= start_date,
    )
    if exclude_id is not None:
        query = query.filter(models.Sprint.id != exclude_id)
    return query.first()


def create_sprint(db: Session, project_id: int, sprint: schemas.SprintCreate) -> models.Sprint:
    db_sprint = models.Sprint(
        project_id=project_id,
        name=sprint.name.strip(),
        start_date=sprint.start_date,
        end_date=sprint.end_date,
    )
    db.add(db_sprint)
    db.commit()
    db.refresh(db_sprint)
    return db_sprint


def update_sprint(db: Session, db_sprint: models.Sprint, sprint: schemas.SprintCreate) -> models.Sprint:
    db_sprint.name = sprint.name.strip()
    db_sprint.start_date = sprint.start_date
    db_sprint.end_date = sprint.end_date
    db.commit()
    db.refresh(db_sprint)
    return db_sprint


def delete_sprint(db: Session, db_sprint: models.Sprint) -> None:
    """Supprime un sprint en conservant les heures et comptes-rendus qui y
    étaient rattachés : ils sont simplement détachés. On ne s'en remet pas au
    ON DELETE SET NULL de la base : time_entries.sprint_id a pu être ajoutée
    en production par sync_missing_columns, qui ne crée pas la clé étrangère.
    Les attributions de rôles du sprint, elles, sont supprimées (cascade)."""
    for model in (models.TimeEntry, models.MeetingReport):
        db.query(model).filter(model.sprint_id == db_sprint.id).update(
            {model.sprint_id: None}, synchronize_session=False
        )
    db.delete(db_sprint)
    db.commit()


def list_categories(db: Session, project_id: int) -> list[models.Category]:
    return (
        db.query(models.Category)
        .filter(models.Category.project_id == project_id)
        .order_by(models.Category.name)
        .all()
    )


def get_category(db: Session, project_id: int, category_id: int) -> models.Category | None:
    return (
        db.query(models.Category)
        .filter(models.Category.project_id == project_id, models.Category.id == category_id)
        .first()
    )


def create_category(db: Session, project_id: int, category: schemas.CategoryCreate) -> models.Category:
    db_category = models.Category(project_id=project_id, name=category.name.strip())
    db.add(db_category)
    db.commit()
    db.refresh(db_category)
    return db_category


def list_team_roles(db: Session, project_id: int) -> list[models.TeamRole]:
    return (
        db.query(models.TeamRole)
        .filter(models.TeamRole.project_id == project_id)
        .order_by(models.TeamRole.id)
        .all()
    )


def get_team_role(db: Session, project_id: int, role_id: int) -> models.TeamRole | None:
    return (
        db.query(models.TeamRole)
        .filter(models.TeamRole.project_id == project_id, models.TeamRole.id == role_id)
        .first()
    )


def create_team_role(db: Session, project_id: int, name: str) -> models.TeamRole:
    db_role = models.TeamRole(project_id=project_id, name=name)
    db.add(db_role)
    db.commit()
    db.refresh(db_role)
    return db_role


def rename_team_role(db: Session, db_role: models.TeamRole, name: str) -> models.TeamRole:
    db_role.name = name
    db.commit()
    db.refresh(db_role)
    return db_role


def delete_team_role(db: Session, db_role: models.TeamRole) -> None:
    db.delete(db_role)
    db.commit()


def list_sprint_role_assignments(db: Session, sprint_id: int) -> list[models.SprintRoleAssignment]:
    return (
        db.query(models.SprintRoleAssignment)
        .filter(models.SprintRoleAssignment.sprint_id == sprint_id)
        .order_by(models.SprintRoleAssignment.id)
        .all()
    )


def replace_sprint_role_assignments(
    db: Session, sprint_id: int, assignments: list[tuple[int, int]]
) -> list[models.SprintRoleAssignment]:
    """Remplace l'intégralité des assignations de rôles d'un sprint par la
    liste (role_id, account_id) fournie."""
    db.query(models.SprintRoleAssignment).filter(models.SprintRoleAssignment.sprint_id == sprint_id).delete()
    seen: set[tuple[int, int]] = set()
    for role_id, account_id in assignments:
        pair = (role_id, account_id)
        if pair in seen:
            continue
        seen.add(pair)
        db.add(models.SprintRoleAssignment(sprint_id=sprint_id, role_id=role_id, account_id=account_id))
    db.commit()
    return list_sprint_role_assignments(db, sprint_id)


def _get_membership(db: Session, project_id: int, account_id: int) -> models.ProjectMembership | None:
    return (
        db.query(models.ProjectMembership)
        .filter(
            models.ProjectMembership.project_id == project_id,
            models.ProjectMembership.account_id == account_id,
        )
        .first()
    )


def add_project_member(db: Session, project_id: int, account_id: int) -> models.ProjectMembership:
    """Accorde un accès immédiat (créateur du projet, ou administrateur qui rejoint)."""
    membership = _get_membership(db, project_id, account_id)
    if membership is not None:
        if membership.status != "approved":
            membership.status = "approved"
            membership.decided_at = datetime.utcnow()
            db.commit()
            db.refresh(membership)
        return membership

    membership = models.ProjectMembership(project_id=project_id, account_id=account_id, status="approved")
    db.add(membership)
    db.commit()
    db.refresh(membership)
    return membership


def request_project_membership(db: Session, project_id: int, account_id: int) -> models.ProjectMembership:
    """Soumet une demande d'adhésion en attente de validation par un administrateur."""
    membership = _get_membership(db, project_id, account_id)
    if membership is not None:
        if membership.status == "rejected":
            membership.status = "pending"
            membership.decided_at = None
            db.commit()
            db.refresh(membership)
        return membership

    membership = models.ProjectMembership(project_id=project_id, account_id=account_id, status="pending")
    db.add(membership)
    db.commit()
    db.refresh(membership)
    return membership


def is_approved_member(db: Session, project_id: int, account_id: int) -> bool:
    membership = _get_membership(db, project_id, account_id)
    return membership is not None and membership.status == "approved"


def backfill_legacy_memberships(db: Session) -> int:
    """Crée une adhésion approuvée pour chaque compte ayant saisi des heures sur
    un projet sans avoir de ligne d'adhésion (données antérieures au
    rattachement explicite). Exécuté au démarrage : ces membres historiques
    deviennent des membres ordinaires, visibles dans la liste des membres et
    révocables, au lieu de garder un accès implicite impossible à retirer.
    Les comptes déjà retirés (adhésion "rejected") ne sont pas concernés."""
    pairs = (
        db.query(models.TimeEntry.project_id, models.TimeEntry.account_id)
        .outerjoin(
            models.ProjectMembership,
            (models.ProjectMembership.project_id == models.TimeEntry.project_id)
            & (models.ProjectMembership.account_id == models.TimeEntry.account_id),
        )
        .filter(models.ProjectMembership.id.is_(None))
        .distinct()
        .all()
    )
    for project_id, account_id in pairs:
        db.add(models.ProjectMembership(project_id=project_id, account_id=account_id, status="approved"))
    if pairs:
        db.commit()
    return len(pairs)


def list_approved_members(db: Session, project_id: int) -> list[models.Account]:
    return (
        db.query(models.Account)
        .join(models.ProjectMembership, models.ProjectMembership.account_id == models.Account.id)
        .filter(
            models.ProjectMembership.project_id == project_id,
            models.ProjectMembership.status == "approved",
        )
        .order_by(models.Account.email)
        .all()
    )


def get_approved_membership(db: Session, project_id: int, account_id: int) -> models.ProjectMembership | None:
    membership = _get_membership(db, project_id, account_id)
    if membership is not None and membership.status == "approved":
        return membership
    return None


def remove_project_member(db: Session, membership: models.ProjectMembership) -> None:
    """Retire l'accès d'un membre. La ligne d'adhésion est conservée en statut
    "rejected" plutôt que supprimée : sans elle, is_approved_member retomberait
    sur la règle de compatibilité (saisies existantes) et un membre ayant déjà
    saisi des heures garderait l'accès. Il peut toujours redemander à rejoindre."""
    membership.status = "rejected"
    membership.decided_at = datetime.utcnow()
    db.commit()


def list_pending_membership_requests(db: Session) -> list[models.ProjectMembership]:
    return (
        db.query(models.ProjectMembership)
        .filter(models.ProjectMembership.status == "pending")
        .order_by(models.ProjectMembership.created_at)
        .all()
    )


def get_membership_request(db: Session, request_id: int) -> models.ProjectMembership | None:
    return db.get(models.ProjectMembership, request_id)


def decide_membership_request(
    db: Session, membership: models.ProjectMembership, *, approve: bool
) -> models.ProjectMembership:
    membership.status = "approved" if approve else "rejected"
    membership.decided_at = datetime.utcnow()
    db.commit()
    db.refresh(membership)
    return membership


def list_membership_statuses_for_account(db: Session, account_id: int) -> dict[int, str]:
    return {
        m.project_id: m.status
        for m in db.query(models.ProjectMembership).filter(models.ProjectMembership.account_id == account_id)
    }


def list_projects_for_account(db: Session, account_id: int) -> list[models.Project]:
    statuses = list_membership_statuses_for_account(db, account_id)
    project_ids = [project_id for project_id, status in statuses.items() if status == "approved"]
    if not project_ids:
        return []

    return (
        db.query(models.Project)
        .filter(models.Project.id.in_(project_ids))
        .order_by(models.Project.name)
        .all()
    )


def get_account(db: Session, account_id: int) -> models.Account | None:
    return db.get(models.Account, account_id)


def get_or_create_account(db: Session, email: str) -> models.Account:
    # Les adresses e-mail ne sont pas sensibles à la casse : "Alice@x.fr" et
    # "alice@x.fr" doivent désigner le même compte (mêmes projets, même statut
    # d'administrateur), quelle que soit la casse renvoyée par le fournisseur.
    email = email.strip()
    account = (
        db.query(models.Account)
        .filter(func.lower(models.Account.email) == email.lower())
        .order_by(models.Account.id)
        .first()
    )
    if account is not None:
        return account

    account = models.Account(email=email.lower())
    db.add(account)
    try:
        db.commit()
    except IntegrityError:
        # Première visite : plusieurs requêtes parallèles (/api/me,
        # /api/projects...) créent le même compte ; une seule l'emporte.
        db.rollback()
        return (
            db.query(models.Account)
            .filter(func.lower(models.Account.email) == email.lower())
            .order_by(models.Account.id)
            .first()
        )
    db.refresh(account)
    return account


def promote_to_admin(db: Session, account: models.Account) -> models.Account:
    account.is_admin = True
    db.commit()
    db.refresh(account)
    return account


def list_project_contributors(db: Session, project_id: int) -> list[tuple[models.Account, float]]:
    return (
        db.query(models.Account, func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .join(models.TimeEntry, models.TimeEntry.account_id == models.Account.id)
        .filter(models.TimeEntry.project_id == project_id)
        .group_by(models.Account.id)
        .order_by(models.Account.email)
        .all()
    )


def list_time_entries_for_project(db: Session, project_id: int) -> list[models.TimeEntry]:
    return db.query(models.TimeEntry).filter(models.TimeEntry.project_id == project_id).all()


def list_recent_time_entries_for_project(db: Session, project_id: int, limit: int) -> list[models.TimeEntry]:
    return (
        db.query(models.TimeEntry)
        .filter(models.TimeEntry.project_id == project_id)
        .order_by(models.TimeEntry.date.desc(), models.TimeEntry.id.desc())
        .limit(limit)
        .all()
    )


def count_time_entries(db: Session, project_id: int) -> int:
    return db.query(func.count(models.TimeEntry.id)).filter(models.TimeEntry.project_id == project_id).scalar() or 0


def sum_project_hours(db: Session, project_id: int) -> float:
    return (
        db.query(func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .filter(models.TimeEntry.project_id == project_id)
        .scalar()
        or 0.0
    )


def _query_hours_by_github_issue(db: Session, project_id: int):
    """Heures par issue : une entrée rattachée à N issues compte pour
    duree / N sur chacune, pour que la somme par issue reste égale au total
    des heures rattachées (pas de double comptage)."""
    links = models.time_entry_issues
    issue_counts = (
        db.query(links.c.time_entry_id.label("time_entry_id"), func.count().label("issue_count"))
        .group_by(links.c.time_entry_id)
        .subquery()
    )
    share = models.TimeEntry.duration_hours / issue_counts.c.issue_count
    return (
        db.query(models.GithubIssue, func.coalesce(func.sum(share), 0.0))
        .join(links, links.c.github_issue_id == models.GithubIssue.id)
        .join(models.TimeEntry, models.TimeEntry.id == links.c.time_entry_id)
        .join(issue_counts, issue_counts.c.time_entry_id == models.TimeEntry.id)
        .filter(models.TimeEntry.project_id == project_id)
        .group_by(models.GithubIssue.id)
    )


def _without_github_issue():
    return ~models.TimeEntry.github_issues.any()


def sum_hours_by_github_issue(db: Session, project_id: int) -> list[tuple[models.GithubIssue, float]]:
    return _query_hours_by_github_issue(db, project_id).all()


def sum_unattached_hours(db: Session, project_id: int) -> float:
    return (
        db.query(func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .filter(models.TimeEntry.project_id == project_id, _without_github_issue())
        .scalar()
        or 0.0
    )


def sum_hours_by_category(db: Session, project_id: int) -> list[tuple[models.Category, float]]:
    return (
        db.query(models.Category, func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .join(models.TimeEntry, models.TimeEntry.category_id == models.Category.id)
        .filter(models.TimeEntry.project_id == project_id)
        .group_by(models.Category.id)
        .all()
    )


def sum_unattached_category_hours(db: Session, project_id: int) -> float:
    return (
        db.query(func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .filter(models.TimeEntry.project_id == project_id, models.TimeEntry.category_id.is_(None))
        .scalar()
        or 0.0
    )


def sum_hours_for_sprint(db: Session, project_id: int, sprint_id: int) -> float:
    return (
        db.query(func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .filter(models.TimeEntry.project_id == project_id, models.TimeEntry.sprint_id == sprint_id)
        .scalar()
        or 0.0
    )


def sum_hours_by_account_for_sprint(
    db: Session, project_id: int, sprint_id: int
) -> list[tuple[models.Account, float]]:
    return (
        db.query(models.Account, func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .join(models.TimeEntry, models.TimeEntry.account_id == models.Account.id)
        .filter(models.TimeEntry.project_id == project_id, models.TimeEntry.sprint_id == sprint_id)
        .group_by(models.Account.id)
        .all()
    )


def sum_hours_by_github_issue_for_sprint(
    db: Session, project_id: int, sprint_id: int
) -> list[tuple[models.GithubIssue, float]]:
    return _query_hours_by_github_issue(db, project_id).filter(models.TimeEntry.sprint_id == sprint_id).all()


def sum_unattached_hours_for_sprint(db: Session, project_id: int, sprint_id: int) -> float:
    return (
        db.query(func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0))
        .filter(
            models.TimeEntry.project_id == project_id,
            models.TimeEntry.sprint_id == sprint_id,
            _without_github_issue(),
        )
        .scalar()
        or 0.0
    )


def list_time_entries_for_account(db: Session, project_id: int, account_id: int) -> list[models.TimeEntry]:
    return (
        db.query(models.TimeEntry)
        .filter(models.TimeEntry.project_id == project_id, models.TimeEntry.account_id == account_id)
        .order_by(models.TimeEntry.date.desc(), models.TimeEntry.id.desc())
        .all()
    )


def get_github_issue(db: Session, project_id: int, issue_id: int) -> models.GithubIssue | None:
    return (
        db.query(models.GithubIssue)
        .filter(models.GithubIssue.project_id == project_id, models.GithubIssue.id == issue_id)
        .first()
    )


def get_github_issues(db: Session, project_id: int, issue_ids: list[int]) -> list[models.GithubIssue]:
    if not issue_ids:
        return []
    return (
        db.query(models.GithubIssue)
        .filter(models.GithubIssue.project_id == project_id, models.GithubIssue.id.in_(issue_ids))
        .all()
    )


def create_time_entry(
    db: Session,
    project_id: int,
    account_id: int,
    entry: schemas.TimeEntryCreate,
    github_issues: list[models.GithubIssue],
) -> models.TimeEntry:
    db_entry = models.TimeEntry(
        project_id=project_id,
        account_id=account_id,
        date=entry.date,
        duration_hours=entry.duration_hours,
        description=entry.description,
        github_issues=github_issues,
        sprint_id=entry.sprint_id,
        category_id=entry.category_id,
    )
    db.add(db_entry)
    db.commit()
    db.refresh(db_entry)
    return db_entry


def get_time_entry(db: Session, project_id: int, entry_id: int) -> models.TimeEntry | None:
    return (
        db.query(models.TimeEntry)
        .filter(models.TimeEntry.project_id == project_id, models.TimeEntry.id == entry_id)
        .first()
    )


def update_time_entry(
    db: Session,
    db_entry: models.TimeEntry,
    entry: schemas.TimeEntryCreate,
    github_issues: list[models.GithubIssue],
) -> models.TimeEntry:
    db_entry.date = entry.date
    db_entry.duration_hours = entry.duration_hours
    db_entry.description = entry.description
    db_entry.github_issues = github_issues
    db_entry.sprint_id = entry.sprint_id
    db_entry.category_id = entry.category_id
    db.commit()
    db.refresh(db_entry)
    return db_entry


def delete_time_entry(db: Session, db_entry: models.TimeEntry) -> None:
    db.delete(db_entry)
    db.commit()


def rename_category(db: Session, db_category: models.Category, name: str) -> models.Category:
    db_category.name = name
    db.commit()
    db.refresh(db_category)
    return db_category


def set_display_name(db: Session, account: models.Account, display_name: str | None) -> models.Account:
    account.display_name = display_name
    db.commit()
    db.refresh(account)
    return account


def list_reports(
    db: Session, project_id: int, report_type: str | None = None, sprint_id: int | None = None
) -> list[models.MeetingReport]:
    query = db.query(models.MeetingReport).filter(models.MeetingReport.project_id == project_id)
    if report_type is not None:
        query = query.filter(models.MeetingReport.type == report_type)
    if sprint_id is not None:
        query = query.filter(models.MeetingReport.sprint_id == sprint_id)
    return query.order_by(models.MeetingReport.meeting_date.desc(), models.MeetingReport.id.desc()).all()


def get_report(db: Session, project_id: int, report_id: int) -> models.MeetingReport | None:
    return (
        db.query(models.MeetingReport)
        .filter(models.MeetingReport.project_id == project_id, models.MeetingReport.id == report_id)
        .first()
    )


def find_daily_on_date(db: Session, project_id: int, meeting_date) -> models.MeetingReport | None:
    return (
        db.query(models.MeetingReport)
        .filter(
            models.MeetingReport.project_id == project_id,
            models.MeetingReport.type == "daily",
            models.MeetingReport.meeting_date == meeting_date,
        )
        .first()
    )


def get_daily_entry(db: Session, report_id: int, account_id: int) -> models.DailyEntry | None:
    return (
        db.query(models.DailyEntry)
        .filter(models.DailyEntry.report_id == report_id, models.DailyEntry.account_id == account_id)
        .first()
    )


def get_document_logo(db: Session, project_id: int, position: str) -> models.ProjectDocumentLogo | None:
    return (
        db.query(models.ProjectDocumentLogo)
        .filter(models.ProjectDocumentLogo.project_id == project_id, models.ProjectDocumentLogo.position == position)
        .first()
    )


def list_document_logo_positions(db: Session, project_id: int) -> list[str]:
    rows = (
        db.query(models.ProjectDocumentLogo.position)
        .filter(models.ProjectDocumentLogo.project_id == project_id)
        .all()
    )
    return sorted(row[0] for row in rows)


def sum_hours_for_account_on_date(
    db: Session, project_id: int, account_id: int, day, exclude_entry_id: int | None = None
) -> float:
    query = db.query(func.coalesce(func.sum(models.TimeEntry.duration_hours), 0.0)).filter(
        models.TimeEntry.project_id == project_id,
        models.TimeEntry.account_id == account_id,
        models.TimeEntry.date == day,
    )
    if exclude_entry_id is not None:
        query = query.filter(models.TimeEntry.id != exclude_entry_id)
    return float(query.scalar() or 0.0)
