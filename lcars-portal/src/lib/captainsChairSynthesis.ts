// Captain's Chair synthesis (MSN-0364, revised for the Captain's Chair +
// LifeOS Command Experience redesign) — pure functions, no React/fetch.
// Turns the same signals the old 5-badge situation strip rendered
// independently into one interpreted Command Status, per the brief's core
// principle: "the workbenches produce information, Captain's Chair
// produces meaning." Template-based by design (Captain-locked decision,
// mission doc §10) — must render instantly with zero network dependency,
// unlike Captain's Brief's LLM synthesis.
//
// P0 correctness repair: this module used to take a RecoveryPostureBand/
// CapacityBand pair sourced from useROSData() (the retired get_recovery_
// posture() RPC, `?? mockPosture` fallback). That let a day with literally
// no capacity check-in render a fabricated STABLE/MODERATE sentence with
// full confidence. It now takes the canonical Human Systems assessed
// context (SystemPostureBand + has_checkin_today), the same object Ready
// Room and Weekly Review already consume — see
// src/app/api/human-systems/assessed-context.ts. deriveSystemPosture(null)
// already returns UNKNOWN with an honest message, so "no check-in today"
// propagates as UNKNOWN here rather than needing a second mock-detection
// path.
//
// Command-Experience vNext (Phase 2): HQ health is now taken as the
// already-interpreted CaptainChairSummary posture (NORMAL/DEGRADED/
// ATTENTION/UNKNOWN, hqStatusInterpreter.ts's buildCaptainChairSummary())
// instead of a raw failed-job count re-derived from /api/agent-status. Only
// ATTENTION counts as an environment concern — DEGRADED is HQ's own
// business and needs no response (mission §9.7/§10: "System Status is
// normally tiny," a degraded HQ is "no action required yet").

import type { SystemPostureBand } from '@/app/human-systems-workbench/_components/types';
import type { HQPosture } from './hqStatusInterpreter';

/** Mirrors assessed-context.ts's `available_capacity` field. */
export type AvailableCapacity = 'green' | 'orange' | 'red' | 'unknown';

export interface CommandStatusInputs {
  /** Canonical NOW posture (assessed-context.ts). Already UNKNOWN when
   *  hasCheckinToday is false — never fed a mock value. */
  posture: SystemPostureBand;
  /** assessed-context.ts's posture_message — real, deriveSystemPosture()
   *  output, safe to surface verbatim. */
  postureMessage: string;
  availableCapacity: AvailableCapacity;
  hasCheckinToday: boolean;
  /** True only when the /api/human-systems/context fetch itself failed —
   *  distinct from a successful response reporting hasCheckinToday: false. */
  humanSystemsUnavailable: boolean;
  operationalRisk: 'GREEN' | 'AMBER' | 'RED' | null;
  operationalRiskUnknown: boolean;
  escalateCount: number;
  /** null = genuinely unknown (source fetch failed), not zero. */
  interruptNow: number | null;
  emergencyCount: number;
  emergencyWorstTier: 'emergency_warning' | 'watch_and_act' | null;
  /** HQ V1 Integration QA §24: 'stale' means the last successful Emergency
   *  Alert Hub collection cycle is older than the Hub's own staleness
   *  threshold — surfaced so "Stable" is never confused with "we stopped
   *  checking a while ago." */
  emergencyFreshness: 'fresh' | 'stale';
  /** What the alert count cannot see (EmergencyAlertsSummary.caveat). */
  emergencyCaveat?: string | null;
  /** Canonical HQ Status posture (hqStatusInterpreter.ts), not a raw job
   *  count — see module header. */
  hqPosture: HQPosture;
  hqSummary: string | null;
  /** True only when the HQ Status overview fetch itself failed. */
  hqUnavailable: boolean;
}

export interface CommandStatusResult {
  posture: SystemPostureBand;
  /** One-line interpretation — the sentence the whole redesign hinges on. */
  interpretation: string;
  /** Distinct personal/environment/command lines, brief §6. */
  personalLine: string;
  environmentLine: string;
  postureLine: string;
  /** True when something needs urgent attention regardless of posture —
   *  Needs You should never be empty when this is true. */
  hasUrgentException: boolean;
  /** Exposed so the Command State layer (commandState.ts) can compose the
   *  top-level "what kind of day is this" posture without re-deriving
   *  personal/environment concern itself — see that module's header. */
  hasPersonalConcern: boolean;
  hasEnvironmentConcern: boolean;
}

const POSTURE_LABEL: Record<SystemPostureBand, string> = {
  ENGAGE: 'Good capacity',
  STEADY: 'Steady',
  PROTECT: 'Lower capacity',
  RECOVER: 'Very low capacity',
  RESET: 'Unsettled',
  UNKNOWN: 'Unknown',
};

function personalConcern(posture: SystemPostureBand, availableCapacity: AvailableCapacity): boolean {
  return (
    posture === 'PROTECT' ||
    posture === 'RECOVER' ||
    posture === 'RESET' ||
    availableCapacity === 'orange' ||
    availableCapacity === 'red'
  );
}

function environmentConcern(inputs: CommandStatusInputs): boolean {
  return (
    inputs.operationalRisk === 'RED' ||
    inputs.escalateCount > 0 ||
    inputs.emergencyWorstTier === 'emergency_warning' ||
    (inputs.interruptNow ?? 0) > 0 ||
    inputs.hqPosture === 'attention'
  );
}

function personalLineFor(inputs: CommandStatusInputs): string {
  if (inputs.humanSystemsUnavailable) return 'Human Systems is unavailable — treat capacity as unknown, not clear.';
  if (!inputs.hasCheckinToday) return `No check-in today — ${inputs.postureMessage}`;
  if (inputs.posture === 'RECOVER') return `Capacity is very low today.`;
  if (inputs.posture === 'RESET') return `Your system looks unsettled.`;
  if (inputs.posture === 'PROTECT') return `Capacity is lower than usual.`;
  return `Capacity is available.`;
}

function environmentLineFor(inputs: CommandStatusInputs): string {
  const parts: string[] = [];
  if (inputs.emergencyWorstTier === 'emergency_warning') parts.push(`${inputs.emergencyCount} active emergency alert${inputs.emergencyCount === 1 ? '' : 's'}`);
  else if (inputs.emergencyWorstTier === 'watch_and_act') parts.push(`${inputs.emergencyCount} alert${inputs.emergencyCount === 1 ? '' : 's'} under watch`);
  if (inputs.operationalRisk === 'RED') parts.push('operational risk RED');
  else if (inputs.escalateCount > 0) parts.push(`${inputs.escalateCount} threat${inputs.escalateCount === 1 ? '' : 's'} at escalate`);
  if ((inputs.interruptNow ?? 0) > 0) parts.push(`${inputs.interruptNow} item${inputs.interruptNow === 1 ? '' : 's'} flagged to interrupt now`);
  if (inputs.hqPosture === 'attention') parts.push(inputs.hqSummary ?? 'HQ needs your attention');

  const staleCaveat = inputs.emergencyFreshness === 'stale'
    ? ' Emergency alert check is overdue — may not reflect the latest alerts.'
    : '';
  const caveat = inputs.emergencyCaveat ? ` ${inputs.emergencyCaveat}` : '';

  if (parts.length === 0) {
    const base = inputs.hqUnavailable || inputs.hqPosture === 'unknown' || inputs.operationalRiskUnknown
      ? 'Mostly stable — some sources unavailable, see Situation for detail.'
      : inputs.emergencyCaveat
        ? 'Stable — no elevated risk, systems nominal.'
        : 'Stable — no emergency alerts, no elevated risk, systems nominal.';
    return base + staleCaveat + caveat;
  }
  return `Not clear: ${parts.join('; ')}.${staleCaveat}${caveat}`;
}

/** The one sentence the redesign hinges on. Deterministic 2x2 matrix over
 * personal/environment concern, per brief §6's worked example. */
function interpretationFor(hasPersonal: boolean, hasEnvironment: boolean, posture: SystemPostureBand): string {
  const postureLabel = POSTURE_LABEL[posture];
  if (!hasPersonal && !hasEnvironment) {
    return 'Capacity and the external environment are both stable — nothing currently requires intervention.';
  }
  if (!hasPersonal && hasEnvironment) {
    return 'Capacity is fine, but something in the environment needs attention — see Needs You.';
  }
  if (hasPersonal && !hasEnvironment) {
    return `Capacity is lower than usual, and the external environment is stable. Easier options may suit today; nothing outside needs you to push past that.`;
  }
  return `Capacity is lower than usual and something external needs attention — you may want to deal with it anyway, in the smallest way that works. See Needs You.`;
}

export function deriveCommandStatus(inputs: CommandStatusInputs): CommandStatusResult {
  const posture: SystemPostureBand = inputs.humanSystemsUnavailable ? 'UNKNOWN' : inputs.posture;
  const hasEnvironment = environmentConcern(inputs);
  // A stale/absent check-in never contributes a personal concern signal —
  // "unknown" must not silently read as "fine" OR as "constrained." It
  // shows up honestly in the interpretation branch below instead.
  const hasPersonal = !inputs.humanSystemsUnavailable && inputs.hasCheckinToday && personalConcern(posture, inputs.availableCapacity);

  let interpretation: string;
  if (inputs.humanSystemsUnavailable) {
    interpretation = 'Human Systems is unavailable — check connection. Treat capacity as unknown, not clear.';
  } else if (!inputs.hasCheckinToday) {
    interpretation = hasEnvironment
      ? 'No check-in today, so capacity is unknown — something in the environment needs attention. See Needs You.'
      : 'No check-in today, so capacity is unknown. The external environment is stable.';
  } else {
    interpretation = interpretationFor(hasPersonal, hasEnvironment, posture);
  }

  return {
    posture,
    interpretation,
    personalLine: personalLineFor(inputs),
    environmentLine: environmentLineFor(inputs),
    postureLine: inputs.humanSystemsUnavailable
      ? 'Unknown — data error'
      : !inputs.hasCheckinToday
        ? 'Unknown — no check-in today'
        : POSTURE_LABEL[posture],
    hasUrgentException: inputs.emergencyWorstTier === 'emergency_warning' || (inputs.interruptNow ?? 0) > 0,
    hasPersonalConcern: hasPersonal,
    hasEnvironmentConcern: hasEnvironment,
  };
}

// ── Needs You priority ordering ─────────────────────────────────────────────
// Brief §7: "urgency and severity should not be treated as the same thing."
// Lower number = higher priority, rendered first.

export type NeedsYouKind = 'safety' | 'time_critical' | 'blocker' | 'approval' | 'review' | 'triage';

const KIND_PRIORITY: Record<NeedsYouKind, number> = {
  safety: 0,
  time_critical: 1,
  blocker: 2,
  approval: 3,
  review: 4,
  triage: 5,
};

export interface NeedsYouItem {
  id: string;
  kind: NeedsYouKind;
  title: string;
  detail: string;
  href: string;
  actionLabel: string;
  /** Mission 7 deferred-register item 2 (closed): a second, optional path
   * straight into Ready Room's Unstick Me decompose flow for this same
   * task — only set for personal-task execution items. Lets the Captain
   * choose "Help me start" right from the Needs You item itself instead of
   * needing the ambient widget or a manual Ready Room mode switch. Not a
   * new classification of "which tasks are stuck" (no such signal exists
   * upstream, and mission §4 rules out building one) — every personal-task
   * item gets both options; the Captain picks. */
  helpMeStartHref?: string;
}

export function sortNeedsYou(items: NeedsYouItem[]): NeedsYouItem[] {
  return [...items].sort((a, b) => KIND_PRIORITY[a.kind] - KIND_PRIORITY[b.kind]);
}
