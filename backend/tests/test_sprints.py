def create_test_project(client, name="Projet Sprints", email="alice@test.local"):
    client.headers["X-Dev-Email"] = email
    return client.post("/api/projects", json={"name": name}).json()


def test_list_sprints_for_unknown_project_returns_404(client):
    client.headers["X-Dev-Email"] = "alice@test.local"
    response = client.get("/api/projects/999/sprints")
    assert response.status_code == 404


def test_list_sprints_empty_by_default(client):
    project = create_test_project(client)
    response = client.get(f"/api/projects/{project['id']}/sprints")
    assert response.status_code == 200
    assert response.json() == []


def test_create_sprint_for_unknown_project_returns_404(client):
    client.headers["X-Dev-Email"] = "alice@test.local"
    response = client.post(
        "/api/projects/999/sprints",
        json={"name": "Sprint 1", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )
    assert response.status_code == 404


def test_create_sprint_requires_name(client):
    project = create_test_project(client)
    response = client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )
    assert response.status_code == 422


def test_create_sprint_end_date_must_be_after_start_date(client):
    project = create_test_project(client)
    response = client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 1", "start_date": "2026-08-14", "end_date": "2026-08-01"},
    )
    assert response.status_code == 422


def test_create_sprint_success_has_no_overlap_warning(client):
    project = create_test_project(client)
    response = client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 1", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["sprint"]["name"] == "Sprint 1"
    assert body["sprint"]["project_id"] == project["id"]
    assert body["overlap_warning"] is None

    listed = client.get(f"/api/projects/{project['id']}/sprints").json()
    assert len(listed) == 1


def test_create_overlapping_sprint_returns_explicit_warning_but_still_creates(client):
    project = create_test_project(client)
    client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 1", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )

    response = client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 2", "start_date": "2026-08-10", "end_date": "2026-08-24"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["overlap_warning"] is not None
    assert "Sprint 1" in body["overlap_warning"]

    listed = client.get(f"/api/projects/{project['id']}/sprints").json()
    assert len(listed) == 2


def test_create_non_overlapping_sprint_has_no_warning(client):
    project = create_test_project(client)
    client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 1", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )

    response = client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 2", "start_date": "2026-08-15", "end_date": "2026-08-28"},
    )
    assert response.status_code == 201
    assert response.json()["overlap_warning"] is None


def _create_sprint(client, project_id, name="Sprint 1", start="2026-08-01", end="2026-08-14"):
    return client.post(
        f"/api/projects/{project_id}/sprints",
        json={"name": name, "start_date": start, "end_date": end},
    ).json()["sprint"]


def test_update_sprint_changes_dates_and_name(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])

    response = client.put(
        f"/api/projects/{project['id']}/sprints/{sprint['id']}",
        json={"name": "Sprint 1 bis", "start_date": "2026-08-03", "end_date": "2026-08-17"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["sprint"]["id"] == sprint["id"]
    assert body["sprint"]["name"] == "Sprint 1 bis"
    assert body["sprint"]["start_date"] == "2026-08-03"
    assert body["sprint"]["end_date"] == "2026-08-17"
    assert body["overlap_warning"] is None

    listed = client.get(f"/api/projects/{project['id']}/sprints").json()
    assert [(s["name"], s["start_date"], s["end_date"]) for s in listed] == [
        ("Sprint 1 bis", "2026-08-03", "2026-08-17")
    ]


def test_update_sprint_end_date_must_be_after_start_date(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])

    response = client.put(
        f"/api/projects/{project['id']}/sprints/{sprint['id']}",
        json={"name": "Sprint 1", "start_date": "2026-08-14", "end_date": "2026-08-01"},
    )
    assert response.status_code == 422


def test_update_sprint_into_overlap_returns_warning(client):
    project = create_test_project(client)
    _create_sprint(client, project["id"], name="Sprint 1", start="2026-08-01", end="2026-08-14")
    sprint_2 = _create_sprint(client, project["id"], name="Sprint 2", start="2026-08-15", end="2026-08-28")

    response = client.put(
        f"/api/projects/{project['id']}/sprints/{sprint_2['id']}",
        json={"name": "Sprint 2", "start_date": "2026-08-10", "end_date": "2026-08-28"},
    )
    assert response.status_code == 200
    assert "Sprint 1" in response.json()["overlap_warning"]


def test_update_sprint_does_not_warn_about_itself(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])

    response = client.put(
        f"/api/projects/{project['id']}/sprints/{sprint['id']}",
        json={"name": "Sprint 1", "start_date": "2026-08-02", "end_date": "2026-08-13"},
    )
    assert response.json()["overlap_warning"] is None


def test_update_unknown_sprint_returns_404(client):
    project = create_test_project(client)

    response = client.put(
        f"/api/projects/{project['id']}/sprints/999",
        json={"name": "Sprint 1", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )
    assert response.status_code == 404


def test_update_sprint_of_another_project_returns_404(client):
    project_a = create_test_project(client, name="Projet A")
    project_b = create_test_project(client, name="Projet B")
    sprint = _create_sprint(client, project_a["id"])

    response = client.put(
        f"/api/projects/{project_b['id']}/sprints/{sprint['id']}",
        json={"name": "Sprint 1", "start_date": "2026-08-01", "end_date": "2026-08-14"},
    )
    assert response.status_code == 404


def test_update_sprint_requires_project_membership(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])

    client.headers["X-Dev-Email"] = "mallory@test.local"
    response = client.put(
        f"/api/projects/{project['id']}/sprints/{sprint['id']}",
        json={"name": "Sprint 1", "start_date": "2026-09-01", "end_date": "2026-09-14"},
    )
    assert response.status_code == 403


def test_create_sprint_rejects_out_of_range_dates(client):
    project = create_test_project(client)
    response = client.post(
        f"/api/projects/{project['id']}/sprints",
        json={"name": "Sprint 0", "start_date": "0001-01-01", "end_date": "9999-12-31"},
    )
    assert response.status_code == 422


# --- Suppression d'un sprint ---


def test_given_a_sprint_when_a_member_deletes_it_then_it_is_no_longer_listed(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"], name="Sprint 1")
    _create_sprint(client, project["id"], name="Sprint 2", start="2026-08-15", end="2026-08-28")

    response = client.delete(f"/api/projects/{project['id']}/sprints/{sprint['id']}")
    assert response.status_code == 204

    listed = client.get(f"/api/projects/{project['id']}/sprints").json()
    assert [s["name"] for s in listed] == ["Sprint 2"]


def test_given_an_unknown_sprint_when_deleting_it_then_404(client):
    project = create_test_project(client)

    response = client.delete(f"/api/projects/{project['id']}/sprints/999")
    assert response.status_code == 404


def test_given_a_sprint_of_another_project_when_deleting_it_then_404_and_it_is_kept(client):
    project_a = create_test_project(client, name="Projet A")
    project_b = create_test_project(client, name="Projet B")
    sprint = _create_sprint(client, project_a["id"])

    response = client.delete(f"/api/projects/{project_b['id']}/sprints/{sprint['id']}")
    assert response.status_code == 404
    assert len(client.get(f"/api/projects/{project_a['id']}/sprints").json()) == 1


def test_given_a_non_member_when_deleting_a_sprint_then_403_and_it_is_kept(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])

    client.headers["X-Dev-Email"] = "mallory@test.local"
    response = client.delete(f"/api/projects/{project['id']}/sprints/{sprint['id']}")
    assert response.status_code == 403

    client.headers["X-Dev-Email"] = "alice@test.local"
    assert len(client.get(f"/api/projects/{project['id']}/sprints").json()) == 1


def test_given_time_entries_on_a_sprint_when_deleting_it_then_entries_are_kept_without_sprint(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])
    entry = client.post(
        f"/api/projects/{project['id']}/time-entries",
        json={"date": "2026-08-03", "duration_hours": 2, "description": "Dev", "sprint_id": sprint["id"]},
    ).json()
    assert entry["sprint_id"] == sprint["id"]

    response = client.delete(f"/api/projects/{project['id']}/sprints/{sprint['id']}")
    assert response.status_code == 204

    entries = client.get(f"/api/projects/{project['id']}/time-entries").json()
    assert [(e["id"], e["duration_hours"], e["sprint_id"], e["sprint"]) for e in entries] == [
        (entry["id"], 2, None, None)
    ]


def test_given_a_report_on_a_sprint_when_deleting_it_then_the_report_is_kept_without_sprint(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])
    report = client.post(
        f"/api/projects/{project['id']}/reports",
        json={"type": "sprint_review", "sprint_id": sprint["id"], "meeting_date": "2026-08-14"},
    ).json()
    assert report["sprint_id"] == sprint["id"]

    response = client.delete(f"/api/projects/{project['id']}/sprints/{sprint['id']}")
    assert response.status_code == 204

    kept = client.get(f"/api/projects/{project['id']}/reports/{report['id']}")
    assert kept.status_code == 200
    assert kept.json()["sprint_id"] is None


def test_given_role_assignments_on_a_sprint_when_deleting_it_then_it_is_deleted(client):
    project = create_test_project(client)
    sprint = _create_sprint(client, project["id"])
    roles = client.get(f"/api/projects/{project['id']}/roles").json()
    alice_id = client.get("/api/me").json()["id"]
    client.put(
        f"/api/projects/{project['id']}/sprints/{sprint['id']}/role-assignments",
        json={"assignments": [{"role_id": roles[0]["id"], "account_id": alice_id}]},
    )

    response = client.delete(f"/api/projects/{project['id']}/sprints/{sprint['id']}")
    assert response.status_code == 204
    assert client.get(f"/api/projects/{project['id']}/sprints/{sprint['id']}/role-assignments").status_code == 404
    assert client.get(f"/api/projects/{project['id']}/roles").json() == roles
