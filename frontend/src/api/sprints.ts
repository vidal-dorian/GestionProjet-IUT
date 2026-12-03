import { devAuthHeaders } from "./authHeaders";
import { ApiError, extractErrorMessage } from "./projects";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export interface Sprint {
  id: number;
  project_id: number;
  name: string;
  start_date: string;
  end_date: string;
  created_at: string;
}

export interface SprintInput {
  name: string;
  start_date: string;
  end_date: string;
}

export interface SprintWriteResult {
  sprint: Sprint;
  overlap_warning: string | null;
}

export interface SprintRoleAssignment {
  role_id: number;
  role_name: string;
  account_id: number;
  account_email: string;
}

export interface BurndownPoint {
  date: string;
  remaining_points: number;
}

export interface BurndownIssue {
  id: number;
  number: number;
  title: string;
  url: string;
  state: string;
  story_points: number | null;
  github_closed_on: string | null;
  closed_on_override: string | null;
  effective_closed_on: string | null;
}

export interface BurndownChartData {
  sprint: Sprint;
  total_points: number;
  matched_issue_count: number;
  unestimated_issue_count: number;
  ideal: BurndownPoint[];
  actual: BurndownPoint[];
  issues: BurndownIssue[];
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const message = extractErrorMessage(body?.detail, response.status);
    throw new ApiError(response.status, message);
  }
  return response.json() as Promise<T>;
}

export function listSprints(projectId: number | string): Promise<Sprint[]> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints`, {
    credentials: "include",
    headers: devAuthHeaders(),
  }).then((res) => handleResponse<Sprint[]>(res));
}

export function createSprint(projectId: number | string, input: SprintInput): Promise<SprintWriteResult> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints`, {
    method: "POST",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...devAuthHeaders() },
    body: JSON.stringify(input),
  }).then((res) => handleResponse<SprintWriteResult>(res));
}

export function updateSprint(
  projectId: number | string,
  sprintId: number | string,
  input: SprintInput,
): Promise<SprintWriteResult> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints/${sprintId}`, {
    method: "PUT",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...devAuthHeaders() },
    body: JSON.stringify(input),
  }).then((res) => handleResponse<SprintWriteResult>(res));
}

export function deleteSprint(projectId: number | string, sprintId: number | string): Promise<void> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints/${sprintId}`, {
    method: "DELETE",
    credentials: "include",
    headers: devAuthHeaders(),
  }).then(async (res) => {
    if (!res.ok) {
      const body = await res.json().catch(() => null);
      throw new ApiError(res.status, extractErrorMessage(body?.detail, res.status));
    }
  });
}

export function getSprintBurndown(
  projectId: number | string,
  sprintId: number | string,
): Promise<BurndownChartData> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints/${sprintId}/burndown`, {
    credentials: "include",
    headers: devAuthHeaders(),
  }).then((res) => handleResponse<BurndownChartData>(res));
}

/* `null` revient à la date de clôture de GitHub. */
export function setIssueClosedOn(
  projectId: number | string,
  issueId: number,
  closedOn: string | null,
): Promise<BurndownIssue> {
  return fetch(`${API_URL}/api/projects/${projectId}/github/issues/${issueId}/closed-on`, {
    method: "PUT",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...devAuthHeaders() },
    body: JSON.stringify({ closed_on: closedOn }),
  }).then((res) => handleResponse<BurndownIssue>(res));
}

export function listSprintRoleAssignments(
  projectId: number | string,
  sprintId: number | string,
): Promise<SprintRoleAssignment[]> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints/${sprintId}/role-assignments`, {
    credentials: "include",
    headers: devAuthHeaders(),
  }).then((res) => handleResponse<SprintRoleAssignment[]>(res));
}

export function replaceSprintRoleAssignments(
  projectId: number | string,
  sprintId: number | string,
  assignments: { role_id: number; account_id: number }[],
): Promise<SprintRoleAssignment[]> {
  return fetch(`${API_URL}/api/projects/${projectId}/sprints/${sprintId}/role-assignments`, {
    method: "PUT",
    credentials: "include",
    headers: { "Content-Type": "application/json", ...devAuthHeaders() },
    body: JSON.stringify({ assignments }),
  }).then((res) => handleResponse<SprintRoleAssignment[]>(res));
}
