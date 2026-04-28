"use client";

import { useEffect, useMemo, useState } from "react";
import Image from "next/image";
import { useRouter } from "next/navigation";
import { Badge, Button, Card, CardBody, CardHeader, Divider, Input, Label, Mono } from "../../components/ui";
import { apiFetch } from "../../lib/api";
import { ArrowRight, Eye, EyeOff, GitBranch, Github, Mail, RefreshCw, Zap } from "lucide-react";

type ConnectStatus = {
  connected: boolean;
  email: string;
  repo?: string | null;
  repos?: string[];
  login?: string | null;
  reason?: string;
  last_synced_at?: string | null;
  updated_at?: string | null;
};

type RepoRow = {
  full_name: string;
  private: boolean;
  default_branch?: string;
  updated_at?: string;
};

type AgentRunRow = {
  id: string;
  created_at: string;
  status: string;
  trigger_type?: string;
  trigger_reason?: string;
  email_provider?: string;
  security_mode?: string;
  top_feature_title?: string | null;
  top_feature_score?: number | null;
  pr_url?: string | null;
  fresh_feedback_count?: number | null;
};

type SecurityProfile = {
  email: string;
  mode: string;
  source?: string;
  updated_at?: string;
};

type AutopilotProfile = {
  email: string;
  enabled: boolean;
  mode: string;
  interval_minutes: number;
  min_new_feedback: number;
  email_provider: string;
  max_items: number;
  query: string;
  security_mode?: string | null;
  analyze_params?: Record<string, unknown>;
  last_checked_at?: string | null;
  next_check_at?: string | null;
  last_triggered_at?: string | null;
  last_error?: string | null;
  metadata?: Record<string, unknown>;
  source?: string;
};

type DashboardOverview = {
  email: string;
  autopilot: AutopilotProfile;
  integrations: ConnectStatus[];
  runs: AgentRunRow[];
  metrics: {
    total_runs: number;
    pending_reviews: number;
    pr_created: number;
    running: number;
    failed: number;
    awaiting_review: number;
  };
  approvals_queue: AgentRunRow[];
  autopilot_events?: AutopilotEvent[];
};

type AutopilotEvent = {
  id: number;
  created_at: string;
  level: string;
  event_type: string;
  message: string;
  data?: Record<string, unknown>;
};

type MigrationRunRow = {
  id: string;
  email: string;
  source_platform?: string | null;
  repo_input: string;
  repo_full?: string | null;
  status: string;
  created_at: string;
  updated_at: string;
  output?: Record<string, unknown>;
  error?: string | null;
};

type MigrationEvent = {
  id: number;
  created_at: string;
  level: string;
  step: string;
  message: string;
  data?: Record<string, unknown>;
};

type AuthUser = {
  id: string;
  email: string;
  name?: string | null;
  status?: string;
  approved?: boolean;
  approval_source?: string | null;
};

type AuthResponse = {
  token: string;
  expires_at: string;
  user: AuthUser;
};

const SESSION_TOKEN_KEY = "intent.session.token";
const SESSION_EXPIRES_KEY = "intent.session.expires_at";
const MIGRATION_BUILDERS = ["Lovable", "Bolt", "V0", "Replit", "Cursor"] as const;

export default function HomePage() {
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [emailDraft, setEmailDraft] = useState("");
  const [gmail, setGmail] = useState<ConnectStatus | null>(null);
  const [outlook, setOutlook] = useState<ConnectStatus | null>(null);
  const [github, setGithub] = useState<ConnectStatus | null>(null);

  const [repoQuery, setRepoQuery] = useState("");
  const [allRepos, setAllRepos] = useState<RepoRow[]>([]);
  const [selectedRepos, setSelectedRepos] = useState<Record<string, boolean>>({});

  const [runs, setRuns] = useState<AgentRunRow[]>([]);
  const [approvalsQueue, setApprovalsQueue] = useState<AgentRunRow[]>([]);
  const [dashboardMetrics, setDashboardMetrics] = useState<DashboardOverview["metrics"] | null>(null);
  const [autopilot, setAutopilot] = useState<AutopilotProfile | null>(null);
  const [autopilotDraft, setAutopilotDraft] = useState<AutopilotProfile | null>(null);
  const [autopilotDraftDirty, setAutopilotDraftDirty] = useState(false);
  const [autopilotIntervalInput, setAutopilotIntervalInput] = useState("30");
  const [autopilotMinNewInput, setAutopilotMinNewInput] = useState("1");
  const [autopilotEvents, setAutopilotEvents] = useState<AutopilotEvent[]>([]);
  const [securityMode, setSecurityMode] = useState("mode2");
  const [migrationRepo, setMigrationRepo] = useState("");
  const [migrationSource, setMigrationSource] = useState("auto");
  const [migrationRuns, setMigrationRuns] = useState<MigrationRunRow[]>([]);
  const [migrationLogRunId, setMigrationLogRunId] = useState("");
  const [migrationEventsByRun, setMigrationEventsByRun] = useState<Record<string, MigrationEvent[]>>({});
  const [migrationBuilderIndex, setMigrationBuilderIndex] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [needsEmail, setNeedsEmail] = useState(false);
  const [authMode, setAuthMode] = useState<"login" | "signup">("login");
  const [authName, setAuthName] = useState("");
  const [authPassword, setAuthPassword] = useState("");
  const [showAuthPassword, setShowAuthPassword] = useState(false);
  const [authRemember, setAuthRemember] = useState(true);
  const [authUser, setAuthUser] = useState<AuthUser | null>(null);
  const [authExpiresAt, setAuthExpiresAt] = useState("");
  const [authBusy, setAuthBusy] = useState(false);
  const [setupOpen, setSetupOpen] = useState(true);
  const [showWorkspace, setShowWorkspace] = useState(true);
  const [setupAutoCollapsed, setSetupAutoCollapsed] = useState(false);
  const isApprovedUser = !!authUser?.approved;
  const pendingApproval = !!authUser && !isApprovedUser;

  const hasSavedRepos = useMemo(() => {
    if (!github?.connected) return false;
    const repos = github?.repos || [];
    if (Array.isArray(repos) && repos.length) return true;
    return !!github?.repo;
  }, [github?.connected, github?.repos, github?.repo]);

  const emailConnected = useMemo(
    () => !!gmail?.connected || !!outlook?.connected,
    [gmail?.connected, outlook?.connected],
  );

  const canRun = useMemo(
    () => {
      if (!authUser || !isApprovedUser || !email || !emailConnected) return false;
      if (securityMode === "mode0") return true;
      return !!github?.connected && hasSavedRepos;
    },
    [authUser, isApprovedUser, email, emailConnected, github, hasSavedRepos, securityMode],
  );

  const modeOptions: Array<{ value: string; title: string; subtitle: string }> = [
    {
      value: "mode0",
      title: "Mode 0: Decision-Only",
      subtitle: "No repo access. Outputs Decision Pack, spec, and tasks.",
    },
    {
      value: "mode1",
      title: "Mode 1: Read-Only Repo",
      subtitle: "Can read/index code and propose patches. Cannot create PRs.",
    },
    {
      value: "mode2",
      title: "Mode 2: PR Scoped",
      subtitle: "Can create PRs only after explicit per-run confirmation.",
    },
  ];
  const selectedMode = modeOptions.find((m) => m.value === securityMode) ?? modeOptions[2];
  const latestAutopilotEvent = autopilotEvents.length ? autopilotEvents[autopilotEvents.length - 1] : null;
  const latestAutopilotRunId = String((latestAutopilotEvent?.data as any)?.run_id || "").trim();
  const latestAutopilotSkipReason = String((latestAutopilotEvent?.data as any)?.skip_reason || "").trim();
  const latestAutopilotIsRunningSkip =
    latestAutopilotEvent?.event_type === "check_skipped" && latestAutopilotSkipReason === "agent_run_already_running";
  const latestRunId = String(runs[0]?.id || "").trim();
  const openableRunId = latestAutopilotRunId || latestRunId;
  const latestMigration = migrationRuns.length ? migrationRuns[0] : null;
  const migrationLogEvents = migrationLogRunId ? (migrationEventsByRun[migrationLogRunId] || []) : [];
  const migrationBuilder = MIGRATION_BUILDERS[migrationBuilderIndex] || MIGRATION_BUILDERS[0];
  const availableMigrationRepos = (() => {
    const selected = Object.entries(selectedRepos)
      .filter(([, v]) => !!v)
      .map(([k]) => k);
    if (selected.length) return selected;
    const repos = github?.repos || [];
    return Array.isArray(repos) ? repos.filter((x): x is string => !!x) : [];
  })();

  useEffect(() => {
    if (email) setNeedsEmail(false);
  }, [email]);

  useEffect(() => {
    const existing = (window.localStorage.getItem(SESSION_TOKEN_KEY) || "").trim();
    if (!existing) return;
    apiFetch<{ user: AuthUser; expires_at: string }>("/auth/me")
      .then((res) => {
        const u = res?.user;
        if (!u?.email) throw new Error("Invalid session");
        setAuthUser(u);
        setAuthExpiresAt(String(res?.expires_at || ""));
        setEmail(String(u.email));
        setEmailDraft(String(u.email));
        window.localStorage.setItem("intent.email", String(u.email));
        if (res?.expires_at) {
          window.localStorage.setItem(SESSION_EXPIRES_KEY, String(res.expires_at));
        }
      })
      .catch(() => {
        window.localStorage.removeItem(SESSION_TOKEN_KEY);
        window.localStorage.removeItem(SESSION_EXPIRES_KEY);
      });
  }, []);

  useEffect(() => {
    // Seed selection from server status.
    const repos = github?.repos || [];
    if (!repos.length) return;
    setSelectedRepos((prev) => {
      // Don't clobber user edits in-flight.
      if (Object.keys(prev).length) return prev;
      const next: Record<string, boolean> = {};
      for (const r of repos) next[String(r)] = true;
      return next;
    });
  }, [github?.repos]);

  useEffect(() => {
    if (!autopilot) return;
    if (autopilotDraftDirty) return;
    setAutopilotDraft(autopilot);
    setAutopilotIntervalInput(String(autopilot.interval_minutes ?? 30));
    setAutopilotMinNewInput(String(autopilot.min_new_feedback ?? 1));
  }, [autopilot, autopilotDraftDirty]);

  useEffect(() => {
    if (migrationRepo) return;
    if (!availableMigrationRepos.length) return;
    setMigrationRepo(String(availableMigrationRepos[0]));
  }, [availableMigrationRepos, migrationRepo]);

  useEffect(() => {
    if (migrationLogRunId) return;
    if (!latestMigration?.id) return;
    setMigrationLogRunId(String(latestMigration.id));
  }, [latestMigration?.id, migrationLogRunId]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setMigrationBuilderIndex((prev) => (prev + 1) % MIGRATION_BUILDERS.length);
    }, 1900);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    function onMsg(ev: MessageEvent) {
      if (!ev?.data || typeof ev.data !== "object") return;
      const type = (ev.data as any).type;
      const connectedEmail = String((ev.data as any).email || "").trim();
      if (connectedEmail) {
        setEmail((prev) => prev || connectedEmail);
        setEmailDraft((prev) => prev || connectedEmail);
      }
      if (type === "intent:gmail_connected") {
        refreshStatuses(connectedEmail || email).catch(() => {});
      }
      if (type === "intent:outlook_connected") {
        refreshStatuses(connectedEmail || email).catch(() => {});
      }
      if (type === "intent:github_connected") {
        refreshStatuses(connectedEmail || email).catch(() => {});
        refreshGithubRepos(connectedEmail || email).catch(() => {});
      }
    }
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [email]);

  useEffect(() => {
    if (!email) return;
    refreshStatuses().catch(() => {});
    refreshRuns().catch(() => {});
    refreshGithubRepos().catch(() => {});
    refreshSecurityProfile().catch(() => {});
    refreshDashboardOverview().catch(() => {});
    refreshMigrationRuns().catch(() => {});

    const t = setInterval(() => {
      refreshDashboardOverview().catch(() => {});
      refreshStatuses().catch(() => {});
    }, 4000);

    const migrationTimer = setInterval(() => {
      refreshMigrationRuns().catch(() => {});
    }, 12000);

    return () => {
      clearInterval(t);
      clearInterval(migrationTimer);
    };
  }, [email]);

  useEffect(() => {
    if (!email || !migrationLogRunId) return;
    refreshMigrationEvents(migrationLogRunId).catch(() => {});
    const timer = window.setInterval(() => {
      refreshMigrationEvents(migrationLogRunId).catch(() => {});
    }, 3000);
    return () => window.clearInterval(timer);
  }, [email, migrationLogRunId]);

  useEffect(() => {
    if (!email) return;
    if (!github?.connected) return;
    refreshGithubRepos().catch(() => {});
  }, [email, github?.connected]);

  useEffect(() => {
    if (!canRun || setupAutoCollapsed) return;
    setSetupOpen(false);
    setSetupAutoCollapsed(true);
  }, [canRun, setupAutoCollapsed]);

  async function refreshStatuses(identityEmail = email) {
    if (!identityEmail) return;
    const [g, o, gh] = await Promise.all([
      apiFetch<ConnectStatus>(
        `/connect/gmail/status?email=${encodeURIComponent(identityEmail)}`,
      ),
      apiFetch<ConnectStatus>(
        `/connect/outlook/status?email=${encodeURIComponent(identityEmail)}`,
      ),
      apiFetch<ConnectStatus>(
        `/connect/github/status?email=${encodeURIComponent(identityEmail)}`,
      ),
    ]);
    setGmail(g);
    setOutlook(o);
    setGithub(gh);
  }

  async function refreshRuns() {
    const res = await apiFetch<{ runs: AgentRunRow[] }>("/agent/runs");
    setRuns(res.runs ?? []);
  }

  async function refreshDashboardOverview(identityEmail = email) {
    if (!identityEmail) return;
    const res = await apiFetch<DashboardOverview>(
      `/dashboard/overview?email=${encodeURIComponent(identityEmail)}`,
    );
    setRuns(res.runs ?? []);
    setApprovalsQueue(res.approvals_queue ?? []);
    setDashboardMetrics(res.metrics ?? null);
    setAutopilot(res.autopilot ?? null);
    setAutopilotEvents(Array.isArray(res.autopilot_events) ? res.autopilot_events : []);
    const integrations = Array.isArray(res.integrations) ? res.integrations : [];
    const byProvider: Record<string, ConnectStatus> = {};
    for (const row of integrations) {
      const r = row as any;
      const provider = String(r?.provider || r?.metadata?.provider || "");
      if (!provider) continue;
      byProvider[provider] = row;
    }
    if (byProvider.gmail) setGmail(byProvider.gmail);
    if (byProvider.outlook) setOutlook(byProvider.outlook);
    if (byProvider.github) setGithub(byProvider.github);
  }

  async function refreshSecurityProfile(identityEmail = email) {
    if (!identityEmail) return;
    const res = await apiFetch<SecurityProfile>(
      `/security/profile?email=${encodeURIComponent(identityEmail)}`,
    );
    setSecurityMode(String(res.mode || "mode2"));
  }

  async function refreshMigrationRuns(identityEmail = email) {
    if (!identityEmail) return;
    const res = await apiFetch<{ items: MigrationRunRow[] }>(
      `/migration/runs?email=${encodeURIComponent(identityEmail)}`,
    );
    setMigrationRuns(Array.isArray(res.items) ? res.items : []);
  }

  async function refreshMigrationEvents(runId: string) {
    if (!runId) return;
    const res = await apiFetch<{ events: MigrationEvent[] }>(
      `/migration/runs/${encodeURIComponent(runId)}/events?after_id=0&limit=200`,
    );
    setMigrationEventsByRun((prev) => ({
      ...prev,
      [runId]: Array.isArray(res.events) ? res.events : [],
    }));
  }

  async function refreshGithubRepos(identityEmail = email) {
    if (!identityEmail) return;
    // Only fetch list once connected; avoid noisy errors.
    if (!github?.connected) return;
    try {
      const res = await apiFetch<{ repos: RepoRow[] }>(
        `/connect/github/repos?email=${encodeURIComponent(identityEmail)}`,
      );
      setAllRepos(res.repos ?? []);
    } catch {
      // Non-fatal: repo list can fail if scope is missing; user can reconnect.
      setAllRepos([]);
    }
  }

  async function startMigrationRun() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    const identityEmail = ensureIdentityEmail();
    if (!identityEmail) return;
    const repo = String(migrationRepo || "").trim();
    if (!repo) {
      setErr("Select a connected GitHub repository to run migration.");
      return;
    }
    setBusy("migration-run");
    try {
      await apiFetch<{ id: string; status: string }>("/migration/runs", {
        method: "POST",
        json: {
          email: identityEmail,
          repo,
          source_platform: migrationSource === "auto" ? null : migrationSource,
        },
      });
      await refreshMigrationRuns(identityEmail).catch(() => {});
    } catch (e: any) {
      setErr(String(e?.message || e || "Failed to start migration run."));
    } finally {
      setBusy(null);
    }
  }

  function _persistAuthSession(res: AuthResponse) {
    const token = String(res?.token || "");
    const user = res?.user;
    const exp = String(res?.expires_at || "");
    if (!token || !user?.email) throw new Error("Invalid auth response");
    window.localStorage.setItem(SESSION_TOKEN_KEY, token);
    if (exp) window.localStorage.setItem(SESSION_EXPIRES_KEY, exp);
    window.localStorage.setItem("intent.email", String(user.email));
    setAuthUser(user);
    setAuthExpiresAt(exp);
    setEmail(String(user.email));
    setEmailDraft(String(user.email));
  }

  async function submitAuth() {
    setErr(null);
    const identityEmail = (emailDraft || "").trim().toLowerCase();
    if (!identityEmail) {
      setErr("Enter your email.");
      return;
    }
    if (!authPassword.trim()) {
      setErr("Enter your password.");
      return;
    }
    setAuthBusy(true);
    try {
      const path = authMode === "signup" ? "/auth/signup" : "/auth/login";
      const payload: any = {
        email: identityEmail,
        password: authPassword,
        remember: authRemember,
      };
      if (authMode === "signup") {
        payload.name = (authName || "").trim() || undefined;
      }
      const res = await apiFetch<AuthResponse>(path, { method: "POST", json: payload });
      _persistAuthSession(res);
      setAuthPassword("");
      setNeedsEmail(false);
      await refreshStatuses(identityEmail).catch(() => {});
      await refreshSecurityProfile(identityEmail).catch(() => {});
      await refreshRuns().catch(() => {});
      router.replace("/console#runs");
    } catch (e: any) {
      setErr(String(e?.message || e || "Authentication failed."));
    } finally {
      setAuthBusy(false);
    }
  }

  async function logout() {
    setErr(null);
    setBusy("logout");
    try {
      await apiFetch<any>("/auth/logout", { method: "POST" }).catch(() => {});
    } finally {
      window.localStorage.removeItem(SESSION_TOKEN_KEY);
      window.localStorage.removeItem(SESSION_EXPIRES_KEY);
      setAuthUser(null);
      setAuthExpiresAt("");
      setEmail("");
      setEmailDraft("");
      setGmail(null);
      setOutlook(null);
      setGithub(null);
      setRuns([]);
      setMigrationRuns([]);
      setMigrationRepo("");
      setBusy(null);
    }
  }

  function ensureIdentityEmail(): string | null {
    if (!authUser?.email) {
      setErr("Login first.");
      return null;
    }
    const existing = (email || "").trim();
    if (existing) return existing;
    const draft = (emailDraft || "").trim();
    if (!draft) {
      setNeedsEmail(true);
      setErr("Enter your email to connect.");
      return null;
    }
    const valid = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(draft);
    if (!valid) {
      setNeedsEmail(true);
      setErr("Enter a valid email address.");
      return null;
    }
    setEmail(draft);
    return draft;
  }

  function ensureApprovedAccount(): boolean {
    if (!authUser) {
      setErr("Login first.");
      return false;
    }
    if (!authUser.approved) {
      setErr("Your account is pending approval. Integrations, autopilot, and runs are disabled until you are allowlisted.");
      return false;
    }
    return true;
  }

  async function connectGmail() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (outlook?.connected && !gmail?.connected) {
      setErr("Outlook is connected. Disconnect Outlook first.");
      return;
    }
    const identityEmail = ensureIdentityEmail();
    if (!identityEmail) return;
    setBusy("gmail");
    try {
      let res: any;
      try {
        res = await apiFetch<any>("/connect/gmail/start", {
          method: "POST",
          json: { email: identityEmail },
        });
      } catch (e: any) {
        setErr(String(e?.message || e || "Failed to connect Gmail."));
        return;
      }
      if (res.connected) {
        await refreshStatuses(identityEmail);
        return;
      }
      const url = String(res.auth_url || "");
      if (!url) throw new Error("Missing auth_url");
      window.open(
        url,
        "intent_gmail_oauth",
        "popup,width=520,height=760,noopener,noreferrer",
      );
    } finally {
      setBusy(null);
    }
  }

  async function connectOutlook() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (gmail?.connected && !outlook?.connected) {
      setErr("Gmail is connected. Disconnect Gmail first.");
      return;
    }
    const identityEmail = ensureIdentityEmail();
    if (!identityEmail) return;
    setBusy("outlook");
    try {
      let res: any;
      try {
        res = await apiFetch<any>("/connect/outlook/start", {
          method: "POST",
          json: { email: identityEmail },
        });
      } catch (e: any) {
        setErr(String(e?.message || e || "Failed to connect Outlook."));
        return;
      }
      if (res.connected) {
        await refreshStatuses(identityEmail);
        return;
      }
      const url = String(res.auth_url || "");
      if (!url) throw new Error("Missing auth_url");
      window.open(
        url,
        "intent_outlook_oauth",
        "popup,width=520,height=760,noopener,noreferrer",
      );
    } finally {
      setBusy(null);
    }
  }

  async function disconnectGmail() {
    setErr(null);
    if (!email) {
      setErr("No identity email found.");
      return;
    }
    setBusy("gmail_disconnect");
    try {
      await apiFetch<any>("/connect/gmail/disconnect", {
        method: "POST",
        json: { email },
      });
      await refreshStatuses(email);
    } catch (e: any) {
      setErr(String(e?.message || e || "Failed to disconnect Gmail."));
    } finally {
      setBusy(null);
    }
  }

  async function disconnectOutlook() {
    setErr(null);
    if (!email) {
      setErr("No identity email found.");
      return;
    }
    setBusy("outlook_disconnect");
    try {
      await apiFetch<any>("/connect/outlook/disconnect", {
        method: "POST",
        json: { email },
      });
      await refreshStatuses(email);
    } catch (e: any) {
      setErr(String(e?.message || e || "Failed to disconnect Outlook."));
    } finally {
      setBusy(null);
    }
  }

  async function disconnectGithub() {
    setErr(null);
    if (!email) {
      setErr("No identity email found.");
      return;
    }
    setBusy("github_disconnect");
    try {
      await apiFetch<any>("/connect/github/disconnect", {
        method: "POST",
        json: { email },
      });
      setGithub({
        connected: false,
        email,
        repo: null,
        repos: [],
        login: null,
      });
      setSelectedRepos({});
      setAllRepos([]);
      setRepoQuery("");
      setMigrationRepo("");
      await refreshStatuses(email);
      await refreshGithubRepos(email).catch(() => {});
    } catch (e: any) {
      setErr(String(e?.message || e || "Failed to disconnect GitHub."));
    } finally {
      setBusy(null);
    }
  }

  async function connectGithub() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    const identityEmail = ensureIdentityEmail();
    if (!identityEmail) return;

    setBusy("github");
    try {
      let res: any;
      try {
        res = await apiFetch<any>("/connect/github/start", {
          method: "POST",
          json: { email: identityEmail },
        });
      } catch (e: any) {
        setErr(String(e?.message || e || "Failed to connect GitHub."));
        return;
      }
      if (res.connected) {
        await refreshStatuses(identityEmail);
        await refreshGithubRepos(identityEmail);
        return;
      }
      const url = String(res.auth_url || "");
      if (!url) throw new Error("Missing auth_url");
      window.open(
        url,
        "intent_github_oauth",
        "popup,width=520,height=760,noopener,noreferrer",
      );
    } finally {
      setBusy(null);
    }
  }

  async function saveRepoSelection() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (!email) {
      setErr("Enter your email first.");
      return;
    }
    const repos = Object.entries(selectedRepos)
      .filter(([, v]) => !!v)
      .map(([k]) => k);
    if (!repos.length) {
      setErr("Select at least one repository.");
      return;
    }
    setBusy("repos");
    try {
      await apiFetch<any>("/connect/github/select", {
        method: "POST",
        json: { email, repos, selected_repo: repos[0] },
      });
      await refreshStatuses();
    } finally {
      setBusy(null);
    }
  }

  async function saveSecurityMode(nextMode: string) {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (!email) {
      setErr("Enter your email first.");
      return;
    }
    setBusy("security-mode");
    try {
      const m = String(nextMode || "mode2");
      await apiFetch<any>("/security/profile", {
        method: "POST",
        json: { email, mode: m },
      });
      setSecurityMode(m);
    } catch (e: any) {
      setErr(String(e?.message || e || "Failed to save security mode."));
    } finally {
      setBusy(null);
    }
  }

  async function runAgent() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (!canRun) {
      if (securityMode === "mode0") {
        setErr("Connect Gmail or Outlook first.");
      } else {
        setErr("Connect Gmail/Outlook + GitHub, then select repositories.");
      }
      return;
    }
    setBusy("run");
    try {
      const res = await apiFetch<{ agent_run_id: string }>("/agent/run", {
        method: "POST",
        json: {
          email,
          email_provider: "auto",
          security_mode: securityMode,
          query: "",
          since: null,
          max_items: 200,
          analyze_params: { min_cluster_size: 2 },
        },
      });
      await refreshDashboardOverview().catch(() => {});
      router.push(`/runs/${res.agent_run_id}`);
    } finally {
      setBusy(null);
    }
  }

  async function saveAutopilot() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (!email) {
      setErr("Login first.");
      return;
    }
    const d = autopilotDraft;
    if (!d) return;
    setBusy("autopilot");
    try {
      const intervalParsed = Number(autopilotIntervalInput);
      const minNewParsed = Number(autopilotMinNewInput);
      const payload = {
        email,
        enabled: !!d.enabled,
        mode: String(d.mode || "scheduled"),
        interval_minutes: Number.isFinite(intervalParsed) && intervalParsed > 0 ? intervalParsed : 30,
        min_new_feedback: Number.isFinite(minNewParsed) && minNewParsed > 0 ? minNewParsed : 1,
        email_provider: String(d.email_provider || "auto"),
        max_items: Number(d.max_items || 200),
        query: String(d.query || ""),
        security_mode: d.security_mode || undefined,
        analyze_params: d.analyze_params || { min_cluster_size: 2 },
      };
      const res = await apiFetch<AutopilotProfile>("/autopilot/profile", { method: "POST", json: payload });
      setAutopilot(res);
      setAutopilotDraft(res);
      setAutopilotIntervalInput(String(res.interval_minutes ?? 30));
      setAutopilotMinNewInput(String(res.min_new_feedback ?? 1));
      setAutopilotDraftDirty(false);
      await refreshDashboardOverview().catch(() => {});
    } catch (e: any) {
      setErr(String(e?.message || e || "Failed to save autopilot settings."));
    } finally {
      setBusy(null);
    }
  }

  async function checkAutopilotNow() {
    setErr(null);
    if (!ensureApprovedAccount()) return;
    if (!email) {
      setErr("Login first.");
      return;
    }
    setBusy("autopilot-check");
    try {
      const res = await apiFetch<{ ok: boolean; triggered?: boolean; run_id?: string | null }>("/autopilot/check_now", {
        method: "POST",
        json: { email },
      });
      await refreshDashboardOverview().catch(() => {});
      await refreshStatuses().catch(() => {});
      const runId = String(res?.run_id || "").trim();
      if (runId) {
        router.push(`/runs/${runId}`);
      }
    } catch (e: any) {
      setErr(String(e?.message || e || "Autopilot check failed."));
    } finally {
      setBusy(null);
    }
  }

  function openWorkspace(target: "connect" | "runs", mode?: "login" | "signup") {
    if (mode) setAuthMode(mode);
    setShowWorkspace(true);
    setSetupOpen(true);
    if (typeof window !== "undefined") {
      window.setTimeout(() => {
        document.getElementById(target)?.scrollIntoView({ behavior: "smooth", block: "start" });
      }, 80);
    }
  }

  return (
    <main className="animate-fadeUp">
      <section className="hidden">
        <div className="relative overflow-hidden rounded-3xl border border-black/10 bg-gradient-to-br from-[#fffaf4] via-[#fffefc] to-[#eef7ff] p-5 shadow-soft md:p-7">
          <div className="pointer-events-none absolute -left-14 top-10 h-36 w-36 rounded-full bg-[#ffc887]/16 blur-3xl" />
          <div className="pointer-events-none absolute right-8 top-8 h-28 w-28 rounded-full bg-[#8fd1ff]/12 blur-3xl" />
          <div className="pointer-events-none absolute bottom-10 right-1/3 h-20 w-20 rounded-full bg-[#b9f49f]/12 blur-2xl" />

          <div className="relative">
            <div className="min-w-0">
              <div className="inline-flex items-center gap-2 rounded-full border border-black/10 bg-white/90 px-3 py-1 text-xs font-medium uppercase tracking-[0.18em] text-ink-600">
                <span className="inline-flex h-1.5 w-1.5 rounded-full bg-acid-500" />
                Intent.dev
              </div>

              <h1 className="mt-4 max-w-3xl font-display text-[2.7rem] font-semibold leading-[0.9] tracking-tight text-ink-900 sm:text-[3.45rem] md:text-[4.6rem]">
                What to build.
                <br />
                <span className="text-ink-500">Before you build it.</span>
              </h1>

              <p className="mt-4 max-w-2xl text-sm leading-relaxed text-ink-600 md:text-base">
                Intent continuously turns customer feedback into ranked product decisions and review-ready execution,
                while keeping humans in control of what ships.
              </p>

              <div className="mt-5 flex flex-wrap items-center gap-2">
                <a
                  href="mailto:info@tryintent.dev?subject=Apply%20for%20First%2025%20Founders%20Program"
                  className="inline-flex items-center gap-2 rounded-xl bg-ink-900 px-3.5 py-2 text-sm font-medium text-ink-0 hover:bg-ink-800"
                >
                  First 25 Founders
                  <span className="rounded-full bg-white/15 px-2 py-0.5 text-xs">25 spots</span>
                </a>
                <a
                  href="#how"
                  className="inline-flex items-center gap-2 rounded-xl bg-white px-3.5 py-2 text-sm font-medium text-ink-800 ring-1 ring-black/10 hover:bg-ink-50"
                >
                  Product Deep Dive
                  <ArrowRight className="h-4 w-4" />
                </a>
              </div>

              <div className="mt-5 flex flex-wrap items-center gap-2">
                {!authUser ? (
                  <>
                    <Button onClick={() => openWorkspace("connect", "login")}>Login to Console</Button>
                    <Button variant="ghost" onClick={() => openWorkspace("connect", "signup")}>
                      Sign Up
                    </Button>
                    <div className="text-xs text-ink-500">Opens setup, dashboard, and live run review</div>
                  </>
                ) : (
                  <>
                    <Button onClick={() => openWorkspace("connect")}>Open Console</Button>
                    <Button variant="ghost" onClick={() => openWorkspace("runs")}>
                      Open Dashboard
                    </Button>
                    <div className="text-xs text-ink-500">Signed in as <Mono>{email}</Mono></div>
                  </>
                )}
              </div>

              <div className="mt-8 max-w-4xl rounded-[1.35rem] border border-black/10 bg-white/88 p-4 shadow-soft">
                <div className="mb-3 flex items-center justify-between gap-3">
                  <div className="text-xs font-medium uppercase tracking-[0.16em] text-ink-500">Early adopters</div>
                  <div className="text-xs text-ink-500">Active feedback-to-PR workflows</div>
                </div>

                <div className="relative overflow-hidden rounded-2xl border border-black/10 bg-gradient-to-br from-white via-ink-50/70 to-[#eef7ff] p-4">
                  <div className="pointer-events-none absolute -left-10 top-2 h-24 w-24 rounded-full bg-[#ffc887]/18 blur-2xl" />
                  <div className="pointer-events-none absolute right-6 top-0 h-24 w-24 rounded-full bg-[#8fd1ff]/16 blur-2xl" />
                  <div className="pointer-events-none absolute bottom-2 left-1/3 h-20 w-20 rounded-full bg-[#b9f49f]/16 blur-2xl" />

                  <div className="relative flex min-h-[9.5rem] flex-wrap items-center justify-center gap-3">
                    <div className="flex items-center gap-3 rounded-2xl bg-white/95 px-4 py-3 shadow-[0_8px_24px_rgba(0,0,0,0.06)] ring-1 ring-black/10">
                      <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-ink-50 ring-1 ring-black/10">
                        <Image src="/drive-ai-logo.png" alt="Drive AI logo" width={40} height={40} className="h-7 w-7 object-contain" />
                      </div>
                      <div className="font-display text-base font-semibold tracking-tight text-ink-900">The Drive AI</div>
                    </div>

                    <div className="hidden items-center gap-2 rounded-xl bg-white/75 px-3 py-2 text-xs text-ink-600 ring-1 ring-black/10 sm:flex">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#8fd1ff]" />
                      Autopilot
                    </div>

                    <div className="flex items-center gap-3 rounded-2xl bg-white/95 px-4 py-3 shadow-[0_8px_24px_rgba(0,0,0,0.06)] ring-1 ring-black/10">
                      <div className="flex h-10 w-[4.5rem] items-center justify-center rounded-xl bg-ink-50 px-2 ring-1 ring-black/10">
                        <Image src="/comply-ai-logo.webp" alt="Comply AI logo" width={120} height={30} className="h-6 w-auto object-contain" />
                      </div>
                      <div className="font-display text-base font-semibold tracking-tight text-ink-900">Comply AI</div>
                    </div>

                    <div className="hidden items-center gap-2 rounded-xl bg-white/75 px-3 py-2 text-xs text-ink-600 ring-1 ring-black/10 md:flex">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#b9f49f]" />
                      Review queue
                    </div>
                    <div className="hidden items-center gap-2 rounded-xl bg-white/70 px-3 py-2 text-xs text-ink-500 ring-1 ring-black/10 lg:flex">
                      <span className="h-1.5 w-1.5 rounded-full bg-[#ffb86b]" />
                      PR approvals
                    </div>
                  </div>

                  <div className="pointer-events-none absolute inset-x-6 bottom-3 h-px bg-gradient-to-r from-transparent via-black/10 to-transparent" />
                </div>
              </div>
            </div>
          </div>
        </div>

{/* 
        <div className="grid gap-6 lg:grid-cols-2">
          <Card>
            <CardHeader
              title="Building is fast. Knowing what to build is broken."
              subtitle="Seed to Series A SaaS teams see this pattern over and over"
            />
            <CardBody>
              <div className="grid gap-3 text-sm text-ink-700">
                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Quantified pain
                  </div>
                  <div className="mt-2 grid gap-2">
                    <div>Founders spend 20 to 40% of their time manually parsing feedback.</div>
                    <div>Teams sift through 50 to 200 inputs per month across Slack, support, and interviews.</div>
                    <div>About 70% of shipped features have little measurable impact.</div>
                  </div>
                </div>

                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Why it happens
                  </div>
                  <div className="mt-2 grid gap-2">
                    <div>Decisions are based on gut feel, anecdotes, and scattered tools.</div>
                    <div>Systems thinking gets drowned out by feature requests.</div>
                    <div>Result: wasted cycles, disjointed UX, and lost product momentum.</div>
                  </div>
                </div>
              </div>
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title="Intent is Cursor for product decisions"
              subtitle="Ingest feedback, reason over patterns, and ship system-level proposals"
            />
            <CardBody>
              <div className="grid gap-3 text-sm text-ink-700">
                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    Outcomes
                  </div>
                  <div className="mt-2 grid gap-2">
                    <div>2 to 3x faster path from insight to implementation.</div>
                    <div>Fewer shallow wins, more durable product systems.</div>
                    <div>Clear rationale tied to user pain and usage gaps.</div>
                  </div>
                </div>

                <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                    What it produces
                  </div>
                  <div className="mt-2 grid gap-2">
                    <div>System-level proposals (example: you need ownership models).</div>
                    <div>Plainspoken rationale with quotes and evidence.</div>
                    <div>Tasks optimized for AI coding agents.</div>
                  </div>
                </div>
              </div>
            </CardBody>
          </Card>
        </div> */}
	      </section>

      <section id="connect" className={showWorkspace ? "mb-10" : "hidden"}>
        <div className="relative mb-5 overflow-hidden rounded-3xl border border-black/10 bg-gradient-to-br from-white via-[#fbfdff] to-[#eef7ff] p-4 shadow-soft md:p-5">
          <div className="pointer-events-none absolute -left-10 top-4 h-24 w-24 rounded-full bg-[#ffc887]/14 blur-2xl" />
          <div className="pointer-events-none absolute right-6 top-3 h-20 w-20 rounded-full bg-[#8fd1ff]/14 blur-2xl" />
          <div className="pointer-events-none absolute bottom-3 left-1/3 h-16 w-16 rounded-full bg-[#b9f49f]/10 blur-2xl" />

          <div className="relative grid gap-4 2xl:grid-cols-[minmax(0,1.12fr)_minmax(22rem,0.88fr)] 2xl:items-start">
            <div className="min-w-0">
              <div className="inline-flex items-center gap-2 rounded-full border border-black/10 bg-white/90 px-3 py-1 text-xs font-medium uppercase tracking-[0.16em] text-ink-600">
                <span className="inline-flex h-1.5 w-1.5 rounded-full bg-acid-500" />
                Console
              </div>
              <div className="mt-3 font-display text-2xl font-semibold tracking-tight text-ink-900 md:text-[2rem]">
                Operating workspace
              </div>
              <div className="mt-2 max-w-2xl text-sm text-ink-600">
                Connect accounts once, run manually when needed, and let autopilot keep the queue warm in the background.
              </div>

              <div className="mt-4 grid gap-2 sm:grid-cols-2 2xl:grid-cols-4">
                <div className="rounded-2xl border border-black/10 bg-white/90 px-3 py-2 shadow-[0_6px_18px_rgba(0,0,0,0.03)]">
                  <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Identity</div>
                  <div className="mt-1 truncate text-sm font-medium text-ink-900">{authUser ? (email || "Signed in") : "Not signed in"}</div>
                </div>
                <div className="rounded-2xl border border-black/10 bg-white/90 px-3 py-2 shadow-[0_6px_18px_rgba(0,0,0,0.03)]">
                  <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Customer Inbox</div>
                  <div className="mt-1 text-sm font-medium text-ink-900">{emailConnected ? "Connected" : "Not connected"}</div>
                </div>
                <div className="rounded-2xl border border-black/10 bg-white/90 px-3 py-2 shadow-[0_6px_18px_rgba(0,0,0,0.03)]">
                  <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">GitHub</div>
                  <div className="mt-1 text-sm font-medium text-ink-900">
                    {github?.connected ? `${Object.values(selectedRepos).filter(Boolean).length || (github?.repos?.length || 0)} repo(s)` : "Not connected"}
                  </div>
                </div>
                <div className="rounded-2xl border border-black/10 bg-white/90 px-3 py-2 shadow-[0_6px_18px_rgba(0,0,0,0.03)]">
                  <div className="text-[11px] uppercase tracking-[0.14em] text-ink-500">Mode</div>
                  <div className="mt-1 truncate text-sm font-medium text-ink-900">{selectedMode.title}</div>
                </div>
              </div>
            </div>

            <div className="min-w-0 rounded-2xl border border-black/10 bg-white/92 p-3 shadow-[0_10px_24px_rgba(0,0,0,0.04)]">
              <div className="mb-2 flex items-center justify-between gap-2">
                <div className="text-sm font-semibold text-ink-900">Command Deck</div>
                <Badge tone={pendingApproval ? "warn" : canRun ? "ok" : "neutral"}>
                  {pendingApproval ? "Pending approval" : canRun ? "Ready" : "Setup needed"}
                </Badge>
              </div>
              <div className="grid gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <Button onClick={runAgent} disabled={!canRun || busy === "run"} variant="ghost">
                    {busy === "run" ? "Running..." : "Run Now"}
                    <ArrowRight className="h-4 w-4" />
                  </Button>
                  <Button onClick={checkAutopilotNow} disabled={!authUser || !isApprovedUser || busy === "autopilot-check"} variant="ghost">
                    {busy === "autopilot-check" ? "Checking..." : "Check Now"}
                    <RefreshCw className={"h-4 w-4" + (busy === "autopilot-check" ? " animate-spin" : "")} />
                  </Button>
                  {openableRunId ? (
                    <a
                      href={`/runs/${openableRunId}`}
                      className="inline-flex items-center gap-2 rounded-xl bg-white px-3 py-2 text-sm font-medium text-ink-800 ring-1 ring-black/10 hover:bg-ink-50"
                    >
                      Open Latest Run
                      <ArrowRight className="h-4 w-4" />
                    </a>
                  ) : null}
                </div>
                  <div className="rounded-xl bg-ink-50/80 px-3 py-2 text-xs text-ink-600 ring-1 ring-black/10">
                  {pendingApproval
                    ? "Account pending approval. We’ll unlock integrations, autopilot, and runs after your email is allowlisted."
                    : latestAutopilotEvent
                      ? latestAutopilotEvent.message
                      : "No autopilot activity yet. Use Check Now to verify integrations."}
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="mb-4 flex items-end justify-between gap-4">
          <div>
            <div className="text-xs font-medium uppercase tracking-[0.22em] text-ink-500">
              Console
            </div>
            <div className="mt-2 font-display text-2xl font-semibold tracking-tight text-ink-900">
              Setup and operations
            </div>
          </div>
          <Badge tone={pendingApproval ? "warn" : canRun ? "ok" : "neutral"}>
            {pendingApproval ? "Pending approval" : canRun ? "Ready" : "Not ready"}
          </Badge>
        </div>

        <div className="grid gap-6 2xl:grid-cols-[24rem_minmax(0,1fr)] 2xl:items-start">
          <Card className="min-w-0 border border-black/10 bg-white/92 shadow-soft 2xl:sticky 2xl:top-24">
            <CardHeader
              title="Onboarding"
              subtitle={setupOpen ? "Step through once. After that, runs are agentic." : "Setup is collapsed. Expand anytime to manage integrations, security mode, and autopilot."}
              right={
                <div className="flex items-center gap-2">
                  <Badge tone={pendingApproval ? "warn" : canRun ? "ok" : "neutral"}>
                    {pendingApproval ? "Pending approval" : canRun ? "Setup Ready" : "Setup Incomplete"}
                  </Badge>
                  <Button variant="ghost" onClick={() => setSetupOpen((v) => !v)}>
                    {setupOpen ? "Collapse" : "Expand"}
                  </Button>
                </div>
              }
            />
            {setupOpen ? (
            <CardBody>
              <div className="grid gap-5">
                {!authUser ? (
                  <div className="grid gap-3 rounded-2xl bg-ink-50 p-4 ring-1 ring-black/10">
                    <div className="flex items-center justify-between gap-3">
                      <div className="text-sm font-medium text-ink-800">
                        {authMode === "signup" ? "Create your account" : "Login to Intent"}
                      </div>
                      <Button
                        variant="ghost"
                        onClick={() => setAuthMode((m) => (m === "signup" ? "login" : "signup"))}
                      >
                        {authMode === "signup" ? "Have an account? Login" : "New here? Sign up"}
                      </Button>
                    </div>
                    <div className="grid gap-2">
                      <Label>Email</Label>
                      <Input value={emailDraft} onChange={setEmailDraft} placeholder="you@domain.com" />
                    </div>
                    {authMode === "signup" ? (
                      <div className="grid gap-2">
                        <Label>Name (optional)</Label>
                        <Input value={authName} onChange={setAuthName} placeholder="Your name" />
                      </div>
                    ) : null}
                    <div className="grid gap-2">
                      <Label>Password</Label>
                      <div className="relative">
                        <input
                          value={authPassword}
                          onChange={(e) => setAuthPassword(e.target.value)}
                          type={showAuthPassword ? "text" : "password"}
                          placeholder="••••••••"
                          className="h-10 w-full rounded-xl bg-ink-50 px-3 pr-10 text-sm text-ink-800 ring-1 ring-black/10 placeholder:text-ink-400 focus:outline-none focus:ring-2 focus:ring-cobalt-500"
                        />
                        <button
                          type="button"
                          aria-label={showAuthPassword ? "Hide password" : "Show password"}
                          onClick={() => setShowAuthPassword((v) => !v)}
                          className="absolute right-2 top-1/2 inline-flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-md text-ink-500 hover:bg-black/5 hover:text-ink-800"
                        >
                          {showAuthPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                        </button>
                      </div>
                    </div>
                    <label className="flex items-center gap-2 text-sm text-ink-700">
                      <input
                        type="checkbox"
                        checked={authRemember}
                        onChange={(e) => setAuthRemember(e.target.checked)}
                      />
                      Keep me signed in
                    </label>
                    <Button onClick={submitAuth} disabled={authBusy}>
                      {authBusy ? "Please wait..." : authMode === "signup" ? "Sign up" : "Login"}
                    </Button>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-ink-50 p-3 text-sm text-ink-700 ring-1 ring-black/10">
                    <div>
                      Identity: <Mono>{email}</Mono>
                      <div className="mt-1">
                        <Badge tone={pendingApproval ? "warn" : "ok"}>
                          {pendingApproval ? "Account pending approval" : "Approved"}
                        </Badge>
                      </div>
                      {authExpiresAt ? (
                        <div className="mt-1 text-xs text-ink-500">
                          Session valid until {new Date(authExpiresAt).toLocaleString()}
                        </div>
                      ) : null}
                    </div>
                    <Button onClick={logout} disabled={busy === "logout"} variant="ghost">
                      {busy === "logout" ? "Logging out..." : "Logout"}
                    </Button>
                  </div>
                )}

                {err ? (
                  <div className="rounded-xl bg-red-500/10 px-3 py-2 text-sm text-red-800 ring-1 ring-red-600/20">
                    {err}
                  </div>
                ) : null}

                {pendingApproval ? (
                  <div className="rounded-2xl border border-amber-500/25 bg-amber-50/80 p-4 text-sm text-amber-900">
                    <div className="font-medium">Account pending approval</div>
                    <div className="mt-1 text-amber-800/90">
                      You can sign in and view the console, but integrations, security settings, autopilot, and runs are locked until your email is added to the allowlist.
                    </div>
                  </div>
                ) : null}

                <div className="grid gap-3 rounded-2xl bg-ink-50 p-4 ring-1 ring-black/10">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Step 1
                      </div>
                      <div className="mt-1 flex items-center gap-2 font-display text-base font-semibold text-ink-900">
                        <Mail className="h-4 w-4" />
                        Connect Email
                      </div>
                      <div className="mt-1 text-sm text-ink-600">
                        Connect your inbox in one click. Intent reads your customer emails automatically.
                      </div>
                    </div>
                    {gmail?.connected || outlook?.connected ? (
                      <div className="flex flex-wrap items-center gap-2">
                        {gmail?.connected ? <Badge tone="ok">Gmail connected</Badge> : null}
                        {outlook?.connected ? <Badge tone="ok">Outlook connected</Badge> : null}
                      </div>
                    ) : null}
                  </div>
                  <div className="flex flex-wrap items-center gap-3">
                    <Button
                      onClick={connectGmail}
                      disabled={!authUser || !isApprovedUser || busy === "gmail" || !!gmail?.connected || !!outlook?.connected}
                    >
                      {busy === "gmail"
                        ? "Opening..."
                        : gmail?.connected
                          ? "Gmail Connected"
                          : "Connect Gmail"}
                    </Button>
                    {gmail?.connected ? (
                      <Button onClick={disconnectGmail} disabled={busy === "gmail_disconnect"} variant="ghost">
                        {busy === "gmail_disconnect" ? "Disconnecting..." : "Disconnect Gmail"}
                      </Button>
                    ) : null}
                    <Button
                      onClick={connectOutlook}
                      disabled={!authUser || !isApprovedUser || busy === "outlook" || !!outlook?.connected || !!gmail?.connected}
                      variant="ghost"
                    >
                      {busy === "outlook"
                        ? "Opening..."
                        : outlook?.connected
                          ? "Outlook Connected"
                          : "Connect Outlook"}
                    </Button>
                    {outlook?.connected ? (
                      <Button onClick={disconnectOutlook} disabled={busy === "outlook_disconnect"} variant="ghost">
                        {busy === "outlook_disconnect" ? "Disconnecting..." : "Disconnect Outlook"}
                      </Button>
                    ) : null}
                  </div>
                </div>

<div className="grid gap-4 rounded-[28px] bg-gradient-to-b from-ink-50 to-white p-5 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_12px_40px_rgba(0,0,0,0.06)] ring-1 ring-black/5 lg:p-6">

  {(() => {
    const SOURCE_LOGOS: Record<string, string> = {
      auto: "/logo/lovable.png",
      cursor: "/logo/cursor.png",
      replit: "/logo/replit.png",
      lovable: "/logo/lovable.png",
      v0: "/logo/v0.svg",
      bolt: "/logo/bolt.png",
      other: "/logo/cursor.png",
    };

    const sourceLogo = SOURCE_LOGOS[migrationSource] || "/logos/cursor.svg";

    return (
      <>
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <div className="inline-flex items-center gap-2 rounded-full bg-white px-3 py-1 text-[11px] font-medium uppercase tracking-[0.16em] text-ink-500 ring-1 ring-black/5">
              Step 1.5 — Import your codebase
            </div>

            <div className="mt-3 text-sm text-ink-600">
              Built on Lovable, Bolt, v0, or Replit? Connect your repo and Intent learns your codebase.
            </div>
          </div>

          <Badge
            tone={
              latestMigration?.status === "failed"
                ? "warn"
                : latestMigration?.status === "completed"
                  ? "ok"
                  : "neutral"
            }
          >
            {latestMigration?.status || "not started"}
          </Badge>
        </div>

        <div className="rounded-[24px] bg-white p-5 shadow-sm ring-1 ring-black/5 lg:p-6">
          <div className="flex flex-wrap items-center justify-center gap-3 sm:gap-4 lg:gap-6">
            <div className="group flex h-16 w-16 items-center justify-center rounded-2xl bg-[#111111] shadow-[inset_0_1px_0_rgba(255,255,255,0.06)] ring-1 ring-black/5 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md sm:h-20 sm:w-20">
              <img
                src={sourceLogo}
                alt={migrationSource === "auto" ? "Source platform" : migrationSource}
                className="h-8 w-8 object-contain opacity-95 transition duration-200 group-hover:opacity-100 sm:h-10 sm:w-10"
              />
            </div>

            <div className="flex items-center justify-center text-ink-300">
              <ArrowRight className="h-4 w-4 sm:h-5 sm:w-5" />
            </div>

            <div className="group flex h-16 w-16 items-center justify-center rounded-2xl bg-white ring-1 ring-black/10 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md sm:h-20 sm:w-20">
              <img
                src="/logo/github.svg"
                alt="GitHub"
                className="h-8 w-8 object-contain opacity-95 transition duration-200 group-hover:opacity-100 sm:h-10 sm:w-10"
              />
            </div>

            <div className="flex items-center justify-center text-ink-300">
              <ArrowRight className="h-4 w-4 sm:h-5 sm:w-5" />
            </div>

            <div className="group flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-cobalt-600 to-cobalt-700 ring-1 ring-cobalt-500/30 transition-all duration-200 hover:-translate-y-0.5 hover:shadow-md sm:h-20 sm:w-20">
              <img
                src="/logo/IntentSymbol.png"
                alt="Intent"
                className="h-8 w-8 object-contain opacity-100 sm:h-10 sm:w-10"
              />
            </div>
          </div>
        </div>

        <div className="rounded-[24px] bg-white p-4 shadow-sm ring-1 ring-black/5 lg:p-5">
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_12rem]">
            <div className="grid gap-1.5">
              <Label>Connected GitHub Repository</Label>
              <select
                value={migrationRepo}
                onChange={(e) => setMigrationRepo(e.target.value)}
                disabled={!availableMigrationRepos.length}
                className="h-11 rounded-2xl bg-ink-50 px-4 text-sm text-ink-800 ring-1 ring-black/5 transition focus:bg-white focus:outline-none focus:ring-2 focus:ring-cobalt-500 disabled:bg-ink-50 disabled:text-ink-400"
              >
                {!availableMigrationRepos.length ? (
                  <option value="">Connect GitHub and save a repository first</option>
                ) : null}
                {availableMigrationRepos.map((repo) => (
                  <option key={repo} value={repo}>
                    {repo}
                  </option>
                ))}
              </select>
            </div>

            <div className="grid gap-1.5">
              <Label>Source Platform</Label>
              <select
                value={migrationSource}
                onChange={(e) => setMigrationSource(e.target.value)}
                className="h-11 rounded-2xl bg-ink-50 px-4 text-sm text-ink-800 ring-1 ring-black/5 transition focus:bg-white focus:outline-none focus:ring-2 focus:ring-cobalt-500"
              >
                <option value="auto">Auto-detect</option>
                <option value="lovable">Lovable</option>
                <option value="v0">V0</option>
                <option value="bolt">Bolt</option>
                <option value="replit">Replit</option>
                <option value="cursor">Cursor</option>
                <option value="other">Other</option>
              </select>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button
              onClick={startMigrationRun}
              disabled={
                !authUser ||
                !isApprovedUser ||
                busy === "migration-run" ||
                !migrationRepo.trim() ||
                !availableMigrationRepos.length
              }
              className="h-11 rounded-2xl px-5"
            >
              {busy === "migration-run" ? "Starting..." : "Run Migration Assessment"}
            </Button>

            <Button
              variant="ghost"
              onClick={() => refreshMigrationRuns().catch(() => {})}
              disabled={!authUser || busy === "migration-run"}
              className="h-11 rounded-2xl px-4"
            >
              Refresh
            </Button>
          </div>

          <div className="mt-4 grid gap-3">
            {!availableMigrationRepos.length ? (
              <div className="rounded-2xl bg-amber-50 px-4 py-3 text-sm text-amber-900 ring-1 ring-amber-500/15">
                Connect GitHub and save at least one repository first.
              </div>
            ) : null}

            {migrationRuns.length ? (
              <div className="max-h-72 overflow-auto rounded-[20px] bg-ink-50 p-2 ring-1 ring-black/5">
                <div className="grid gap-2">
                  {migrationRuns.slice(0, 8).map((row) => {
                    const plan = (row.output || {}).plan as any;
                    const readiness = (row.output || {}).readiness as any;
                    const readinessScoring = readiness?.scoring as any;
                    const summary = String(plan?.summary || "").trim();
                    const fit = plan?.fit_score_0_1;
                    const readinessScore = readinessScoring?.overall_score_100;
                    const readinessConfidence = readinessScoring?.overall_confidence_0_1;
                    const weakestDimensions = Array.isArray(readinessScoring?.dimension_scores)
                      ? [...readinessScoring.dimension_scores]
                          .sort((a: any, b: any) => Number(a?.score || 0) - Number(b?.score || 0))
                          .slice(0, 3)
                      : [];

                    return (
                      <div
                        key={row.id}
                        className="rounded-2xl bg-white p-4 shadow-sm ring-1 ring-black/5"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div className="min-w-0">
                            <div className="truncate text-sm font-semibold text-ink-900">
                              {row.repo_full || row.repo_input}
                            </div>
                            <div className="mt-1 text-xs text-ink-500">
                              {new Date(row.created_at).toLocaleString()} ·{" "}
                              {row.source_platform || "auto"}
                            </div>
                          </div>

                          <Badge
                            tone={
                              row.status === "completed"
                                ? "ok"
                                : row.status === "failed"
                                  ? "warn"
                                  : "neutral"
                            }
                          >
                            {row.status}
                          </Badge>
                        </div>

                        <div className="mt-3 flex flex-wrap items-center gap-2">
                          <Button
                            variant={migrationLogRunId === row.id ? "solid" : "ghost"}
                            onClick={() => {
                              setMigrationLogRunId(String(row.id));
                              refreshMigrationEvents(String(row.id)).catch(() => {});
                            }}
                            className="h-9 rounded-2xl px-3 text-xs"
                          >
                            {migrationLogRunId === row.id ? "Showing logs" : "View logs"}
                          </Button>
                        </div>

                        {summary ? (
                          <div className="mt-3 text-sm leading-6 text-ink-700">
                            {summary}
                          </div>
                        ) : null}

                        {fit !== undefined && fit !== null ? (
                          <div className="mt-3 inline-flex items-center gap-2 rounded-full bg-ink-50 px-3 py-1 text-xs text-ink-600 ring-1 ring-black/5">
                            Fit score <Mono>{String(fit)}</Mono>
                          </div>
                        ) : null}

                        {readinessScore !== undefined && readinessScore !== null ? (
                          <div className="mt-3 grid gap-3 rounded-2xl bg-ink-50 p-3 ring-1 ring-black/5">
                            <div className="flex flex-wrap items-center gap-2">
                              <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                                Production Readiness
                              </div>
                              <div className="inline-flex items-center gap-2 rounded-full bg-white px-3 py-1 text-xs text-ink-700 ring-1 ring-black/5">
                                Score <Mono>{String(readinessScore)}/100</Mono>
                              </div>
                              {readinessConfidence !== undefined && readinessConfidence !== null ? (
                                <div className="inline-flex items-center gap-2 rounded-full bg-white px-3 py-1 text-xs text-ink-700 ring-1 ring-black/5">
                                  Confidence <Mono>{String(readinessConfidence)}</Mono>
                                </div>
                              ) : null}
                            </div>
                            {weakestDimensions.length ? (
                              <div className="flex flex-wrap gap-2">
                                {weakestDimensions.map((item: any) => (
                                  <div
                                    key={String(item?.dimension || item?.label || Math.random())}
                                    className="rounded-full bg-white px-3 py-1 text-xs text-ink-700 ring-1 ring-black/5"
                                  >
                                    {String(item?.label || item?.dimension || "Unknown")} ·{" "}
                                    <Mono>{String(item?.score ?? "-")}</Mono>
                                  </div>
                                ))}
                              </div>
                            ) : null}
                            {String(readinessScoring?.summary || "").trim() ? (
                              <div className="text-xs leading-6 text-ink-600">
                                {String(readinessScoring.summary)}
                              </div>
                            ) : null}
                          </div>
                        ) : null}

                        {row.error ? (
                          <div className="mt-3 rounded-xl bg-red-50 px-3 py-2 text-xs text-red-800 ring-1 ring-red-500/15">
                            {String(row.error)}
                          </div>
                        ) : null}

                        {migrationLogRunId === row.id ? (
                          <div className="mt-3 rounded-2xl bg-ink-50 p-3 ring-1 ring-black/5">
                            <div className="flex items-center justify-between gap-2">
                              <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                                Migration Logs
                              </div>
                              <div className="text-xs text-ink-500">
                                {migrationLogEvents.length ? `${migrationLogEvents.length} event(s)` : "No events yet"}
                              </div>
                            </div>
                            <div className="mt-3 max-h-56 overflow-auto rounded-xl bg-white ring-1 ring-black/5">
                              {migrationLogEvents.length ? (
                                <div className="divide-y divide-black/5">
                                  {migrationLogEvents.map((event) => (
                                    <div key={event.id} className="px-3 py-2">
                                      <div className="flex flex-wrap items-center gap-2 text-[11px] uppercase tracking-[0.12em] text-ink-500">
                                        <span>{new Date(event.created_at).toLocaleTimeString()}</span>
                                        <span>{event.level}</span>
                                        <span>{event.step}</span>
                                      </div>
                                      <div className="mt-1 text-sm text-ink-800">{event.message}</div>
                                      {event.data && Object.keys(event.data).length ? (
                                        <div className="mt-1 text-xs text-ink-500">
                                          {Object.entries(event.data)
                                            .slice(0, 4)
                                            .map(([k, v]) => `${k}: ${String(v)}`)
                                            .join(" · ")}
                                        </div>
                                      ) : null}
                                    </div>
                                  ))}
                                </div>
                              ) : (
                                <div className="px-3 py-3 text-sm text-ink-500">No migration events yet.</div>
                              )}
                            </div>
                          </div>
                        ) : null}
                      </div>
                    );
                  })}
                </div>
              </div>
            ) : (
              <div className="rounded-2xl bg-ink-50 px-4 py-3 text-sm text-ink-600 ring-1 ring-black/5">
                No migration runs yet.
              </div>
            )}
          </div>
        </div>
      </>
    );
  })()}
</div>

                <div className="grid gap-3 rounded-2xl bg-ink-50 p-4 ring-1 ring-black/10">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Step 2
                      </div>
                      <div className="mt-1 flex items-center gap-2 font-display text-base font-semibold text-ink-900">
                        <Github className="h-4 w-4" />
                        Connect GitHub
                      </div>
                      <div className="mt-1 text-sm text-ink-600">
                        Connect GitHub and select the repositories Intent can open pull requests against.
                      </div>
                    </div>
                    <Badge tone={github?.connected ? "ok" : "neutral"}>
                      {github?.connected ? "Connected" : "Not connected"}
                    </Badge>
                  </div>

                  <div className="grid gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <Button onClick={connectGithub} disabled={!authUser || !isApprovedUser || busy === "github" || !!github?.connected}>
                        {busy === "github"
                          ? "Connecting..."
                          : github?.connected
                            ? "GitHub Connected"
                            : "Connect GitHub"}
                      </Button>
                      {github?.connected ? (
                        <Button onClick={disconnectGithub} disabled={busy === "github_disconnect"} variant="ghost">
                          {busy === "github_disconnect" ? "Disconnecting..." : "Disconnect GitHub"}
                        </Button>
                      ) : null}
                    </div>

                    {github?.connected ? (
                      <div className="grid gap-3 rounded-2xl bg-white/80 p-4 ring-1 ring-black/10">
                        <div className="flex items-center justify-between gap-3">
                          <div>
                            <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                              Repositories
                            </div>
                            <div className="mt-1 text-sm text-ink-600">
                              Select the repos Intent can modify. You can change this anytime.
                            </div>
                          </div>
                          <Button
                            variant="ghost"
                            onClick={refreshGithubRepos}
                            disabled={busy === "repos"}
                            className="shrink-0"
                          >
                            Refresh
                          </Button>
                        </div>

                        <div className="grid gap-2">
                          <Label>Search</Label>
                          <Input
                            value={repoQuery}
                            onChange={setRepoQuery}
                            placeholder="type to filter (e.g. my-twin)"
                          />
                        </div>

                        <div className="max-h-56 overflow-auto rounded-2xl bg-ink-50 p-2 ring-1 ring-black/10">
                          <div className="grid gap-1">
                            {(allRepos || [])
                              .filter((r) => {
                                const q = (repoQuery || "").trim().toLowerCase();
                                if (!q) return true;
                                return String(r.full_name).toLowerCase().includes(q);
                              })
                              .slice(0, 200)
                              .map((r) => {
                                const key = String(r.full_name);
                                const checked = !!selectedRepos[key];
                                return (
                                  <label
                                    key={key}
                                    className="flex cursor-pointer items-center justify-between gap-3 rounded-xl px-3 py-2 text-sm text-ink-800 hover:bg-white/70"
                                  >
                                    <div className="min-w-0">
                                      <div className="truncate font-medium text-ink-900">
                                        {key}
                                      </div>
                                      <div className="mt-0.5 text-xs text-ink-500">
                                        {r.private ? "Private" : "Public"}
                                        {r.default_branch
                                          ? ` · default: ${r.default_branch}`
                                          : ""}
                                      </div>
                                    </div>
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      onChange={(e) => {
                                        const v = e.target.checked;
                                        setSelectedRepos((prev) => ({
                                          ...prev,
                                          [key]: v,
                                        }));
                                      }}
                                      className="h-4 w-4 accent-ink-900"
                                    />
                                  </label>
                                );
                              })}
                            {!allRepos?.length ? (
                              <div className="px-3 py-2 text-xs text-ink-500">
                                No repositories loaded yet. Click Refresh.
                              </div>
                            ) : null}
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center gap-3">
                          <Button onClick={saveRepoSelection} disabled={!isApprovedUser || busy === "repos"}>
                            {busy === "repos" ? "Saving..." : "Save selection"}
                          </Button>
                          <div className="text-xs text-ink-500">
                            Selected:{" "}
                            <Mono>
                              {Object.values(selectedRepos).filter(Boolean).length}
                            </Mono>
                          </div>
                        </div>
                      </div>
                    ) : null}
                  </div>
                </div>

                <div className="grid gap-3 rounded-2xl bg-ink-50 p-4 ring-1 ring-black/10">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                        Security Mode
                      </div>
                      <div className="mt-1 font-display text-base font-semibold text-ink-900">
                        Runtime Policy Gate
                      </div>
                      <div className="mt-1 text-sm text-ink-600">
                        Choose how much code access each run gets.
                      </div>
                    </div>
                    <Badge tone="neutral">{selectedMode.title}</Badge>
                  </div>

                  <div className="grid gap-2 2xl:grid-cols-3">
                    {modeOptions.map((m) => {
                      const active = securityMode === m.value;
                      return (
                        <button
                          key={m.value}
                          type="button"
                          onClick={() => setSecurityMode(m.value)}
                          className={
                            "rounded-xl border px-3 py-3 text-left transition " +
                            (active
                              ? "border-cobalt-500 bg-cobalt-500/10 ring-1 ring-cobalt-500/40"
                              : "border-black/10 bg-white hover:bg-ink-50")
                          }
                        >
                          <div className="text-sm font-semibold text-ink-900">{m.title}</div>
                          <div className="mt-1 text-xs text-ink-600">{m.subtitle}</div>
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="text-sm text-ink-700">
                      Current policy: <Mono>{selectedMode.title}</Mono>
                    </div>
                    <Button onClick={() => saveSecurityMode(securityMode)} disabled={!isApprovedUser || busy === "security-mode"}>
                      {busy === "security-mode" ? "Saving..." : "Save Security Mode"}
                    </Button>
                  </div>
                </div>

                <div className="grid gap-4 rounded-2xl bg-ink-900 p-4 text-ink-0 ring-1 ring-black/10">
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-200">
                        Step 3
                      </div>
                      <div className="mt-1 flex items-center gap-2 font-display text-base font-semibold">
                        <Zap className="h-4 w-4" />
                        Autopilot + Run Now
                      </div>
                      <div className="mt-1 text-sm text-ink-200">
                        Intent can poll your connected inbox in the background and queue review-ready runs automatically.
                      </div>
                    </div>
                    <Badge tone={autopilotDraft?.enabled ? "ok" : "neutral"}>
                      {autopilotDraft?.enabled ? "Autopilot On" : "Autopilot Off"}
                    </Badge>
                  </div>

                  <div className="grid gap-3 rounded-2xl bg-white/5 p-3 ring-1 ring-white/10">
                    <div className="grid gap-3 2xl:grid-cols-2">
                      <label className="flex items-center gap-2 text-sm text-ink-100">
                        <input
                          type="checkbox"
                          checked={!!autopilotDraft?.enabled}
                          onChange={(e) =>
                            {
                              setAutopilotDraftDirty(true);
                              setAutopilotDraft((prev) =>
                                prev
                                  ? { ...prev, enabled: e.target.checked }
                                  : prev,
                              );
                            }
                          }
                        />
                        Enable background autopilot
                      </label>

                      <div className="grid gap-1">
                        <Label>Provider</Label>
                        <select
                          value={autopilotDraft?.email_provider || "auto"}
                          onChange={(e) =>
                            {
                              setAutopilotDraftDirty(true);
                              setAutopilotDraft((prev) => (prev ? { ...prev, email_provider: e.target.value } : prev));
                            }
                          }
                          className="h-10 rounded-xl bg-white/10 px-3 text-sm text-white ring-1 ring-white/15 focus:outline-none"
                        >
                          <option value="auto" className="text-black">Auto</option>
                          <option value="gmail" className="text-black">Gmail</option>
                          <option value="outlook" className="text-black">Outlook</option>
                        </select>
                      </div>
                    </div>

                    <div className="grid gap-3 2xl:grid-cols-3">
                      <div className="grid gap-1">
                        <Label>Mode</Label>
                        <select
                          value={autopilotDraft?.mode || "scheduled"}
                          onChange={(e) =>
                            {
                              setAutopilotDraftDirty(true);
                              setAutopilotDraft((prev) => (prev ? { ...prev, mode: e.target.value } : prev));
                            }
                          }
                          className="h-10 rounded-xl bg-white/10 px-3 text-sm text-white ring-1 ring-white/15 focus:outline-none"
                        >
                          <option value="scheduled" className="text-black">Scheduled</option>
                          <option value="event_driven" className="text-black">Event-driven</option>
                        </select>
                      </div>
                      <div className="grid gap-1">
                        <Label>Check Every (minutes)</Label>
                        <input
                          type="number"
                          min={5}
                          max={1440}
                          value={autopilotIntervalInput}
                          onChange={(e) => {
                            const raw = e.target.value;
                            setAutopilotDraftDirty(true);
                            setAutopilotIntervalInput(raw);
                            if (raw === "") return;
                            const n = Number(raw);
                            if (!Number.isFinite(n)) return;
                            setAutopilotDraft((prev) => (prev ? { ...prev, interval_minutes: n } : prev));
                          }}
                          className="h-10 rounded-xl bg-white/10 px-3 text-sm text-white ring-1 ring-white/15 focus:outline-none"
                        />
                      </div>
                      <div className="grid gap-1">
                        <Label>Min New Feedback</Label>
                        <input
                          type="number"
                          min={1}
                          max={100}
                          value={autopilotMinNewInput}
                          onChange={(e) => {
                            const raw = e.target.value;
                            setAutopilotDraftDirty(true);
                            setAutopilotMinNewInput(raw);
                            if (raw === "") return;
                            const n = Number(raw);
                            if (!Number.isFinite(n)) return;
                            setAutopilotDraft((prev) => (prev ? { ...prev, min_new_feedback: n } : prev));
                          }}
                          className="h-10 rounded-xl bg-white/10 px-3 text-sm text-white ring-1 ring-white/15 focus:outline-none"
                        />
                      </div>
                    </div>

                    <div className="grid gap-1">
                      <Label>Query (optional)</Label>
                      <Input
                        value={autopilotDraft?.query || ""}
                        onChange={(v) => {
                          setAutopilotDraftDirty(true);
                          setAutopilotDraft((prev) => (prev ? { ...prev, query: v } : prev));
                        }}
                        placeholder="Leave blank to use the default feedback query"
                      />
                    </div>

                    <div className="grid gap-1 text-xs text-ink-200">
                      <div>
                        Last checked:{" "}
                        <Mono>{autopilot?.last_checked_at ? new Date(autopilot.last_checked_at).toLocaleString() : "never"}</Mono>
                      </div>
                      <div>
                        Next check:{" "}
                        <Mono>{autopilot?.next_check_at ? new Date(autopilot.next_check_at).toLocaleString() : "not scheduled"}</Mono>
                      </div>
                      {autopilot?.last_error ? (
                        <div className="text-red-200">Last autopilot error: {autopilot.last_error}</div>
                      ) : null}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-3">
                    <Button onClick={saveAutopilot} disabled={!authUser || !isApprovedUser || busy === "autopilot"}>
                      {busy === "autopilot" ? "Saving..." : "Save Autopilot"}
                    </Button>
                    <Button onClick={checkAutopilotNow} disabled={!authUser || !isApprovedUser || busy === "autopilot-check"} variant="ghost">
                      {busy === "autopilot-check" ? "Checking..." : "Check Now"}
                      <RefreshCw className={"h-4 w-4" + (busy === "autopilot-check" ? " animate-spin" : "")} />
                    </Button>
                    <Button onClick={runAgent} disabled={!canRun || !isApprovedUser || busy === "run"} variant="ghost">
                      {busy === "run" ? "Running..." : "Run Now"}
                      <ArrowRight className="h-4 w-4" />
                    </Button>
                    <div className="text-xs text-ink-200">
                      {securityMode === "mode0"
                        ? "Decision Pack only (no code access)."
                        : securityMode === "mode1"
                          ? "Patch proposal only (read-only repo)."
                          : "Patch + review pack; PR still requires explicit confirmation."}
                    </div>
                  </div>
                </div>
              </div>
            </CardBody>
            ) : (
            <CardBody className="py-3">
              <div className="grid gap-3">
                <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-4">
                  <div className="rounded-2xl bg-ink-50 px-3 py-2 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Identity</div>
                    <div className="mt-1 text-sm font-medium text-ink-900">{authUser ? (email || "Signed in") : "Not signed in"}</div>
                  </div>
                  <div className="rounded-2xl bg-ink-50 px-3 py-2 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Email</div>
                    <div className="mt-1 text-sm font-medium text-ink-900">{emailConnected ? "Connected" : "Not connected"}</div>
                  </div>
                  <div className="rounded-2xl bg-ink-50 px-3 py-2 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">GitHub</div>
                    <div className="mt-1 text-sm font-medium text-ink-900">
                      {github?.connected ? `${Object.values(selectedRepos).filter(Boolean).length || (github?.repos?.length || 0)} repo(s)` : "Not connected"}
                    </div>
                    {github?.connected ? (
                      <div className="mt-2">
                        <Button
                          onClick={disconnectGithub}
                          disabled={busy === "github_disconnect"}
                          variant="ghost"
                          className="h-8 rounded-xl px-2.5 text-xs"
                        >
                          {busy === "github_disconnect" ? "Disconnecting..." : "Disconnect GitHub"}
                        </Button>
                      </div>
                    ) : null}
                  </div>
                  <div className="rounded-2xl bg-ink-50 px-3 py-2 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Autopilot</div>
                    <div className="mt-1 text-sm font-medium text-ink-900">{autopilot?.enabled ? "On" : "Off"}</div>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs text-ink-600">
                  <Badge tone={authUser ? "ok" : "neutral"}>{authUser ? "Signed in" : "Login required"}</Badge>
                  <Badge tone={emailConnected ? "ok" : "neutral"}>{emailConnected ? "Email provider linked" : "Link Gmail/Outlook"}</Badge>
                  <Badge tone={github?.connected ? "ok" : "neutral"}>{github?.connected ? "GitHub linked" : "Link GitHub"}</Badge>
                  <Badge tone={hasSavedRepos || securityMode === "mode0" ? "ok" : "neutral"}>
                    {securityMode === "mode0" ? "Repo optional in Mode 0" : hasSavedRepos ? "Repo selected" : "Select repo"}
                  </Badge>
                  <span className="ml-auto text-ink-500">
                    Security: <Mono>{selectedMode.title}</Mono>
                  </span>
                </div>
              </div>
            </CardBody>
            )}
          </Card>

          <Card id="runs" className="min-w-0 border border-black/10 bg-white/92 shadow-soft">
            <CardHeader
              title="Autopilot Dashboard"
              subtitle="Background activity, approvals queue, and recent runs"
              right={
                <div className="flex items-center gap-2">
                  <Badge tone={autopilot?.last_error ? "bad" : autopilot?.enabled ? "ok" : "neutral"}>
                    {autopilot?.last_error ? "Attention" : autopilot?.enabled ? "Autopilot On" : "Manual"}
                  </Badge>
                  <Button onClick={checkAutopilotNow} disabled={!authUser || !isApprovedUser || busy === "autopilot-check"} variant="ghost" className="h-8 px-2.5 text-xs">
                    {busy === "autopilot-check" ? "Checking..." : "Check Now"}
                  </Button>
                </div>
              }
            />
            <CardBody>
              <div className="grid gap-4">
                <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-4">
                  <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Pending Reviews</div>
                    <div className="mt-2 font-display text-2xl font-semibold text-ink-900">
                      {dashboardMetrics?.pending_reviews ?? approvalsQueue.length}
                    </div>
                  </div>
                  <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Running</div>
                    <div className="mt-2 font-display text-2xl font-semibold text-ink-900">
                      {dashboardMetrics?.running ?? 0}
                    </div>
                  </div>
                  <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">PRs Created</div>
                    <div className="mt-2 font-display text-2xl font-semibold text-ink-900">
                      {dashboardMetrics?.pr_created ?? 0}
                    </div>
                  </div>
                  <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Failed Runs</div>
                    <div className="mt-2 font-display text-2xl font-semibold text-ink-900">
                      {dashboardMetrics?.failed ?? 0}
                    </div>
                  </div>
                </div>

                <div className="grid gap-4 2xl:grid-cols-[minmax(0,0.95fr)_minmax(0,1.05fr)]">
                  <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <div className="text-sm font-semibold text-ink-900">Autopilot Status</div>
                      <Badge tone={autopilot?.last_error ? "bad" : latestAutopilotEvent?.event_type === "run_queued" ? "ok" : "neutral"}>
                        {autopilot?.last_error
                          ? "Error"
                          : latestAutopilotEvent?.event_type === "run_queued"
                            ? "Triggered"
                            : latestAutopilotEvent?.event_type === "check_started"
                              ? "Checking"
                              : autopilot?.enabled
                                ? "Idle"
                                : "Off"}
                      </Badge>
                    </div>
                    <div className="grid gap-2 text-sm text-ink-700">
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 ring-1 ring-black/10">
                        <span>Last check</span>
                        <Mono>{autopilot?.last_checked_at ? new Date(autopilot.last_checked_at).toLocaleString() : "never"}</Mono>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 ring-1 ring-black/10">
                        <span>Next check</span>
                        <Mono>{autopilot?.next_check_at ? new Date(autopilot.next_check_at).toLocaleString() : "not scheduled"}</Mono>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 ring-1 ring-black/10">
                        <span>Last result</span>
                        <span className="text-xs text-ink-600">
                          {latestAutopilotEvent ? latestAutopilotEvent.message : "No activity yet"}
                        </span>
                      </div>
                      {latestAutopilotEvent?.data ? (
                        <div className="rounded-xl bg-white px-3 py-2 text-xs text-ink-600 ring-1 ring-black/10">
                          {typeof (latestAutopilotEvent.data as any)?.fetched_count === "number"
                            ? `Fetched: ${String((latestAutopilotEvent.data as any).fetched_count)}`
                            : "Waiting for first check..."}
                          {typeof (latestAutopilotEvent.data as any)?.previously_seen_count === "number"
                            ? ` · Already seen: ${String((latestAutopilotEvent.data as any).previously_seen_count)}`
                            : ""}
                          {typeof (latestAutopilotEvent.data as any)?.new_feedback_count === "number"
                            ? ` · New: ${String((latestAutopilotEvent.data as any).new_feedback_count)}`
                            : ""}
                          {typeof (latestAutopilotEvent.data as any)?.threshold === "number"
                            ? ` · Threshold: ${String((latestAutopilotEvent.data as any).threshold)}`
                            : ""}
                        </div>
                      ) : null}
                      {openableRunId ? (
                        <div className="flex flex-wrap items-center gap-2">
                          <a
                            href={`/runs/${openableRunId}`}
                            className="inline-flex items-center gap-1 rounded-xl bg-white px-3 py-2 text-xs font-medium text-ink-800 ring-1 ring-black/10 hover:bg-ink-50"
                          >
                            {latestAutopilotIsRunningSkip ? "Open in-progress run" : "Open latest run"}
                            <ArrowRight className="h-3.5 w-3.5" />
                          </a>
                          <div className="text-xs text-ink-500">
                            {latestAutopilotIsRunningSkip
                              ? "Autopilot skipped because this run is still in progress"
                              : latestAutopilotRunId
                                ? "Triggered from autopilot activity"
                                : "Latest available run"}
                          </div>
                        </div>
                      ) : null}
                      {!latestAutopilotEvent ? (
                        <div className="rounded-xl border border-dashed border-black/15 bg-white/70 px-3 py-2 text-xs text-ink-600">
                          No autopilot activity yet. Use <Mono>Check Now</Mono> to verify the integration and see the timeline populate, or use <Mono>Run Now</Mono> for a full visible demo.
                        </div>
                      ) : null}
                    </div>
                  </div>

                  <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                    <div className="mb-2 flex items-center justify-between gap-2">
                      <div className="text-sm font-semibold text-ink-900">Autopilot Activity</div>
                      <Badge tone="neutral">{autopilotEvents.length}</Badge>
                    </div>
                    <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                      {autopilotEvents.length === 0 ? (
                        <div className="rounded-xl border border-dashed border-black/15 bg-white/70 px-3 py-3 text-sm text-ink-500">
                          No activity yet. Autopilot checks and decisions will appear here.
                        </div>
                      ) : (
                        [...autopilotEvents].reverse().map((evt) => (
                          <div key={evt.id} className="rounded-xl bg-white px-3 py-2 ring-1 ring-black/10">
                            <div className="flex items-center justify-between gap-3">
                              <div className="min-w-0 text-sm font-medium text-ink-900 truncate">{evt.message}</div>
                              <Badge tone={evt.level === "error" ? "bad" : evt.level === "warn" ? "warn" : evt.event_type === "run_queued" ? "ok" : "neutral"}>
                                {evt.level}
                              </Badge>
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-ink-500">
                              <span>{new Date(evt.created_at).toLocaleString()}</span>
                              <Mono>{evt.event_type}</Mono>
                              {(evt.data as any)?.provider ? <span>provider: {String((evt.data as any).provider)}</span> : null}
                              {typeof (evt.data as any)?.fetched_count === "number" ? <span>fetched: {String((evt.data as any).fetched_count)}</span> : null}
                              {typeof (evt.data as any)?.previously_seen_count === "number" ? <span>seen: {String((evt.data as any).previously_seen_count)}</span> : null}
                              {typeof (evt.data as any)?.new_feedback_count === "number" ? <span>new: {String((evt.data as any).new_feedback_count)}</span> : null}
                              {(evt.data as any)?.run_id ? <span>run: {String((evt.data as any).run_id).slice(0, 8)}</span> : null}
                            </div>
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                </div>

                <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <div className="text-sm font-semibold text-ink-900">Integrations Health</div>
                    <Badge tone={emailConnected ? "ok" : "neutral"}>{emailConnected ? "Email Connected" : "No Email Connected"}</Badge>
                  </div>
                  <div className="grid gap-2 text-sm">
                    {[gmail, outlook, github]
                      .filter(Boolean)
                      .filter((row) => !!row?.connected)
                      .map((row, idx) => (
                        <div key={idx} className="flex flex-wrap items-center justify-between gap-2 rounded-xl bg-white px-3 py-2 ring-1 ring-black/10">
                          <div className="text-ink-800">
                            {(row === gmail && "Gmail") || (row === outlook && "Outlook") || "GitHub"}
                            {row?.login ? ` · ${row.login}` : ""}
                            {row?.repo ? ` · ${row.repo}` : ""}
                          </div>
                          <div className="text-xs text-ink-500">
                            Last sync: {row?.last_synced_at ? new Date(row.last_synced_at).toLocaleString() : "n/a"}
                          </div>
                        </div>
                      ))}
                    {!gmail?.connected && !outlook?.connected && !github?.connected ? (
                      <div className="text-sm text-ink-500">No integrations connected yet.</div>
                    ) : null}
                  </div>
                </div>

                <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <div className="text-sm font-semibold text-ink-900">Approvals Queue</div>
                    <Badge tone={approvalsQueue.length ? "warn" : "neutral"}>{approvalsQueue.length}</Badge>
                  </div>
                  <div className="grid max-h-72 gap-2 overflow-y-auto pr-1">
                    {approvalsQueue.length === 0 ? (
                      <div className="text-sm text-ink-500">No runs awaiting review right now.</div>
                    ) : (
                      approvalsQueue.slice(0, 20).map((r) => (
                        <a
                          key={r.id}
                          href={`/runs/${r.id}`}
                          className="group flex items-center justify-between rounded-xl bg-white px-3 py-2 ring-1 ring-black/10 hover:bg-white/90"
                        >
                          <div className="min-w-0">
                            <div className="truncate text-sm font-medium text-ink-900">
                              {r.top_feature_title || "Feature proposal"}
                            </div>
                            <div className="mt-1 text-xs text-ink-500">
                              {new Date(r.created_at).toLocaleString()} · {r.trigger_type || "manual"}
                            </div>
                          </div>
                          <span className="inline-flex items-center gap-1 text-xs text-ink-500">
                            Review
                            <ArrowRight className="h-3.5 w-3.5" />
                          </span>
                        </a>
                      ))
                    )}
                  </div>
                </div>

                <div className="rounded-2xl border border-black/10 bg-white p-3 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <div className="text-sm font-semibold text-ink-900">Runs</div>
                    <Badge tone="neutral">{runs.length}</Badge>
                  </div>
                  <div className="max-h-[28rem] overflow-auto rounded-xl bg-white/50 ring-1 ring-black/5">
                    <table className="min-w-full text-left text-sm">
                      <thead className="sticky top-0 z-10 bg-ink-50/95 backdrop-blur">
                        <tr className="text-xs uppercase tracking-[0.12em] text-ink-500">
                          <th className="px-2 py-2">Time</th>
                          <th className="px-2 py-2">Trigger</th>
                          <th className="px-2 py-2">Provider</th>
                          <th className="px-2 py-2">Status</th>
                          <th className="px-2 py-2">Top Feature</th>
                          <th className="px-2 py-2">Action</th>
                        </tr>
                      </thead>
                      <tbody>
                        {runs.length === 0 ? (
                          <tr>
                            <td className="px-2 py-3 text-sm text-ink-500" colSpan={6}>No runs yet.</td>
                          </tr>
                        ) : (
                          runs.map((r) => (
                            <tr key={r.id} className="border-t border-black/10">
                              <td className="px-2 py-2 text-xs text-ink-600 whitespace-nowrap">
                                {new Date(r.created_at).toLocaleString()}
                              </td>
                              <td className="px-2 py-2 text-xs text-ink-700">
                                <div>{r.trigger_type || "manual"}</div>
                                {r.fresh_feedback_count ? (
                                  <div className="text-ink-500">{r.fresh_feedback_count} feedback</div>
                                ) : null}
                              </td>
                              <td className="px-2 py-2 text-xs text-ink-700">{r.email_provider || "auto"}</td>
                              <td className="px-2 py-2">
                                <Badge
                                  tone={
                                    r.status === "failed"
                                      ? "bad"
                                      : r.status === "awaiting_review" || r.status === "pr_created"
                                        ? "ok"
                                        : r.status === "running"
                                          ? "warn"
                                          : "neutral"
                                  }
                                >
                                  {r.status}
                                </Badge>
                              </td>
                              <td className="px-2 py-2 text-xs text-ink-700 max-w-[16rem]">
                                <div className="truncate">{r.top_feature_title || "—"}</div>
                                {typeof r.top_feature_score === "number" ? (
                                  <div className="text-ink-500">score {Number(r.top_feature_score).toFixed(2)}</div>
                                ) : null}
                              </td>
                              <td className="px-2 py-2">
                                <a
                                  href={`/runs/${r.id}`}
                                  className="inline-flex items-center gap-1 text-xs font-medium text-ink-700 hover:text-ink-900"
                                >
                                  Open
                                  <ArrowRight className="h-3.5 w-3.5" />
                                </a>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                <div className="rounded-2xl border border-black/10 bg-white p-3 text-sm text-ink-700 shadow-[0_8px_18px_rgba(0,0,0,0.03)]">
                  <div className="flex items-center gap-2 font-medium">
                    <GitBranch className="h-4 w-4" />
                    Background run path
                  </div>
                  <div className="mt-2 grid gap-1 text-xs text-ink-600">
                    <div>1. Autopilot checks connected email on a schedule</div>
                    <div>2. New feedback is filtered + deduplicated</div>
                    <div>3. Intent runs reasoning and generates a reviewable patch</div>
                    <div>4. Startup reviews and explicitly approves PR creation</div>
                  </div>
                </div>
              </div>
            </CardBody>
          </Card>
        </div>
      </section>
      
      <div className={showWorkspace ? "my-10" : "hidden"}>
        <Divider />
      </div>
	      <section id="how" className="hidden">
        <div className="relative overflow-hidden rounded-3xl bg-white/80 p-6 ring-1 ring-black/10 md:p-8">
          <div className="pointer-events-none absolute -right-20 -top-20 h-56 w-56 rounded-full bg-cobalt-500/10 blur-3xl" />
          <div className="pointer-events-none absolute -bottom-24 -left-20 h-56 w-56 rounded-full bg-acid-500/10 blur-3xl" />

          <div className="relative grid gap-6 lg:grid-cols-[0.9fr_1.1fr]">
            <div>
              <div className="text-xs font-medium uppercase tracking-[0.22em] text-ink-500">
                Product Deep Dive
              </div>
              <div className="mt-2 font-display text-3xl font-semibold tracking-tight text-ink-900">
                Signal to decision to PR.
              </div>
              <div className="mt-3 max-w-xl text-sm leading-relaxed text-ink-600">
                Always-on ingestion, visible reasoning, and review-gated execution.
              </div>
              <div className="mt-4 flex flex-wrap items-center gap-2">
                <Badge tone="neutral">Autopilot</Badge>
                <Badge tone="neutral">Live activity</Badge>
                <Badge tone="neutral">PR approval gate</Badge>
              </div>
            </div>

            <div className="rounded-2xl border border-black/10 bg-white/85 p-4 shadow-soft">
              <div className="text-xs font-medium uppercase tracking-[0.14em] text-ink-500">
                System Flow
              </div>
              <div className="mt-4 grid gap-3">
                <div className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr] md:items-center">
                  <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                    <div className="flex items-center gap-2 text-sm font-semibold text-ink-900">
                      <Mail className="h-4 w-4" />
                      Feedback inboxes
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs">
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">Gmail</span>
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">Outlook</span>
                    </div>
                  </div>
                  <div className="mx-auto hidden h-px w-8 bg-black/15 md:block" />
                  <div className="rounded-2xl bg-ink-50 p-3 ring-1 ring-black/10">
                    <div className="text-sm font-semibold text-ink-900">Noise filter + dedupe</div>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs text-ink-600">
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">fresh only</span>
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">non-feedback out</span>
                    </div>
                  </div>
                  <div className="mx-auto hidden h-px w-8 bg-black/15 md:block" />
                  <div className="rounded-2xl bg-ink-900 p-3 text-white ring-1 ring-black/10">
                    <div className="flex items-center gap-2 text-sm font-semibold">
                      <Zap className="h-4 w-4" />
                      Decision engine
                    </div>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs text-ink-200">
                      <span className="rounded-full bg-white/10 px-2 py-1 ring-1 ring-white/10">cluster</span>
                      <span className="rounded-full bg-white/10 px-2 py-1 ring-1 ring-white/10">score</span>
                      <span className="rounded-full bg-white/10 px-2 py-1 ring-1 ring-white/10">rank</span>
                    </div>
                  </div>
                </div>

                <div className="grid gap-2 md:grid-cols-[1fr_auto_1fr_auto_1fr] md:items-center">
                  <div className="rounded-2xl bg-white p-3 ring-1 ring-black/10">
                    <div className="text-sm font-semibold text-ink-900">Decision Pack</div>
                    <div className="mt-2 h-2 rounded-full bg-ink-100">
                      <div className="h-full w-[84%] rounded-full bg-gradient-to-r from-[#8fd1ff] to-[#b9f49f]" />
                    </div>
                    <div className="mt-2 text-xs text-ink-500">rationale · evidence · tasks</div>
                  </div>
                  <div className="mx-auto hidden h-px w-8 bg-black/15 md:block" />
                  <div className="rounded-2xl bg-white p-3 ring-1 ring-black/10">
                    <div className="text-sm font-semibold text-ink-900">Repo index + retrieval pack</div>
                    <div className="mt-2 grid grid-cols-3 gap-1">
                      <div className="h-8 rounded-lg bg-ink-50 ring-1 ring-black/10" />
                      <div className="h-8 rounded-lg bg-ink-50 ring-1 ring-black/10" />
                      <div className="h-8 rounded-lg bg-ink-50 ring-1 ring-black/10" />
                    </div>
                  </div>
                  <div className="mx-auto hidden h-px w-8 bg-black/15 md:block" />
                  <div className="rounded-2xl bg-white p-3 ring-1 ring-black/10">
                    <div className="text-sm font-semibold text-ink-900">Patch + review + PR</div>
                    <div className="mt-2 flex items-center gap-2 text-xs text-ink-600">
                      <span className="rounded-full bg-ink-50 px-2 py-1 ring-1 ring-black/10">verify</span>
                      <span className="h-px flex-1 bg-black/10" />
                      <span className="rounded-full bg-ink-900 px-2 py-1 text-white">approve</span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div className="mt-6 grid gap-4 lg:grid-cols-3">
          <Card>
            <CardHeader
              title="Input Layer"
              subtitle="Collect the right signal"
              right={
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-cobalt-500/15 text-cobalt-700">
                  <Mail className="h-4 w-4" />
                </span>
              }
            />
            <CardBody>
              <div className="grid gap-3">
                <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
                  <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Sources</div>
                    <div className="mt-2 flex flex-wrap gap-2 text-xs">
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">Gmail</span>
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">Outlook</span>
                      <span className="rounded-full bg-white px-2 py-1 ring-1 ring-black/10">Batch</span>
                    </div>
                  </div>
                  <ArrowRight className="mx-auto h-4 w-4 text-ink-400" />
                  <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Filter</div>
                    <div className="mt-2 space-y-1">
                      <div className="h-2 rounded-full bg-ink-900/10" />
                      <div className="h-2 w-[78%] rounded-full bg-ink-900/10" />
                      <div className="h-2 w-[62%] rounded-full bg-[#8fd1ff]/40" />
                    </div>
                  </div>
                </div>
                <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs uppercase tracking-[0.14em] text-ink-500">Output</span>
                    <Badge tone="ok">Fresh signal only</Badge>
                  </div>
                  <div className="mt-2 text-sm text-ink-700">Scoped, recent customer feedback</div>
                </div>
              </div>
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title="Reasoning Engine"
              subtitle="Convert requests into priorities"
              right={
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-acid-500/20 text-ink-900">
                  <Zap className="h-4 w-4" />
                </span>
              }
            />
            <CardBody>
              <div className="grid gap-3">
                <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Cluster map</div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    <span className="h-3 w-3 rounded-full bg-[#8fd1ff]" />
                    <span className="h-3 w-3 rounded-full bg-[#8fd1ff]" />
                    <span className="h-3 w-3 rounded-full bg-[#ffb86b]" />
                    <span className="h-3 w-3 rounded-full bg-[#b9f49f]" />
                    <span className="h-3 w-3 rounded-full bg-[#b9f49f]" />
                    <span className="h-3 w-3 rounded-full bg-ink-900/60" />
                  </div>
                </div>
                <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2">
                  <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Scoring</div>
                    <div className="mt-2 space-y-1.5">
                      <div className="h-2 w-[92%] rounded-full bg-[#8fd1ff]" />
                      <div className="h-2 w-[76%] rounded-full bg-[#b9f49f]" />
                      <div className="h-2 w-[61%] rounded-full bg-[#ffb86b]" />
                    </div>
                  </div>
                  <ArrowRight className="mx-auto h-4 w-4 text-ink-400" />
                  <div className="rounded-xl bg-white p-3 ring-1 ring-black/10">
                    <div className="text-xs uppercase tracking-[0.14em] text-ink-500">Decision Pack</div>
                    <div className="mt-2 text-sm font-medium text-ink-900">Ranked proposal + why now</div>
                  </div>
                </div>
              </div>
            </CardBody>
          </Card>

          <Card>
            <CardHeader
              title="Execution Layer"
              subtitle="Ship with guardrails"
              right={
                <span className="inline-flex h-7 w-7 items-center justify-center rounded-lg bg-ink-900/10 text-ink-900">
                  <GitBranch className="h-4 w-4" />
                </span>
              }
            />
            <CardBody>
              <div className="grid gap-3">
                <div className="rounded-xl bg-ink-50 p-3 ring-1 ring-black/10">
                  <div className="mb-2 text-xs uppercase tracking-[0.14em] text-ink-500">Policy gate</div>
                  <div className="grid gap-2 text-xs">
                    <div className="flex items-center justify-between rounded-lg bg-white px-2.5 py-2 ring-1 ring-black/10">
                      <span>Mode0</span>
                      <span className="text-ink-500">Decision only</span>
                    </div>
                    <div className="flex items-center justify-between rounded-lg bg-white px-2.5 py-2 ring-1 ring-black/10">
                      <span>Mode1</span>
                      <span className="text-ink-500">Read-only patch proposal</span>
                    </div>
                    <div className="flex items-center justify-between rounded-lg bg-white px-2.5 py-2 ring-1 ring-black/10">
                      <span>Mode2</span>
                      <span className="text-ink-500">PR approval required</span>
                    </div>
                  </div>
                </div>
                <div className="grid grid-cols-[1fr_auto_1fr_auto_1fr] items-center gap-2">
                  <div className="rounded-xl bg-white p-2.5 ring-1 ring-black/10 text-xs text-ink-700">Repo index</div>
                  <ArrowRight className="mx-auto h-3.5 w-3.5 text-ink-400" />
                  <div className="rounded-xl bg-white p-2.5 ring-1 ring-black/10 text-xs text-ink-700">Patch + verify</div>
                  <ArrowRight className="mx-auto h-3.5 w-3.5 text-ink-400" />
                  <div className="rounded-xl bg-ink-900 p-2.5 ring-1 ring-black/10 text-xs text-white">Review → PR</div>
                </div>
              </div>
            </CardBody>
          </Card>
        </div>
      </section>

    </main>
  );
}
