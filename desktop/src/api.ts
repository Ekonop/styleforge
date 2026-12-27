import { invoke } from "@tauri-apps/api/core";

export interface Profile {
  slug: string;
  name: string;
  description: string;
  character: string;
  tone: string;
  custom_instructions: string;
}

export interface Harness {
  harness: string;
  name: string;
  detected: boolean;
  confidence: string;
  channel: string;
  pickup?: string;
  path: string;
  applied_profile: string | null;
  drift: boolean;
  selector?: { path: string; name: string; selected: boolean };
}

export interface Change {
  harness: string;
  name: string;
  kind?: string;
  path: string;
  exists: boolean;
  changed: boolean;
  migration: boolean;
  diff: string;
  action?: string;
  backup?: string;
}

export interface Finding {
  path: string;
  line: number;
  rule: string;
  message: string;
}

export interface CheckReport {
  ok: boolean;
  changed_paths: number;
  findings: Finding[];
}

export interface ScanReport {
  harness: string;
  name: string;
  channel: string;
  files: { path: string; lines: number }[];
  findings: { rule: string; message: string; locations: { path: string; line: number }[] }[];
}

type Workspace = { profiles: Profile[]; harnesses: Harness[] };
export type Preview = { token: string; results: Change[]; warnings?: ScanReport[] };

function request<T>(request: object) {
  return invoke<T>("workspace_request", { request });
}

export const api = {
  workspace: () => request<Workspace>({ action: "workspace" }),
  preview: (profile: string, harnesses: string[], select = false) =>
    request<Preview>({ action: "preview", profile, harnesses, select }),
  apply: (profile: string, harnesses: string[], token: string, select = false) =>
    request<{ results: Change[] }>({ action: "apply", profile, harnesses, token, select }),
  check: (path: string, staged: boolean, status: boolean) =>
    request<CheckReport>({ action: "check", path, staged, status }),
  scan: (harnesses: string[], project?: string) =>
    request<ScanReport[]>({ action: "scan", harnesses, project: project || null }),
  saveProfile: (profile: Partial<Profile>) =>
    request<Profile>({ action: "save_profile", profile }),
};
