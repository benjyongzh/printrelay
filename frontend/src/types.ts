export type Printer = {
  activity: string;
  progress: number | null;
  last_live: string | null;
  cooldown_until: string | null;
  recovery_until: string | null;
  fault: string | null;
};

export type Exhaust = {
  desired_on: boolean;
  observed_on: boolean | null;
  override: 'AUTO' | 'FORCE_ON' | 'FORCE_OFF';
  override_until: string | null;
  error: string | null;
};

export type Event = { at: string; kind: string; detail: string };
export type Snapshot = {
  mode: 'observe' | 'armed';
  mqtt_connected: boolean;
  source_online: boolean | null;
  bambuddy_reachable: boolean | null;
  printers: Record<string, Printer>;
  exhausts: Record<string, Exhaust>;
  events: Event[];
};

export type ExhaustConfig = {
  id: string;
  driver: string;
  cooldown_seconds: number;
  stale_after_seconds: number;
  idle_confirmation_seconds: number;
  recovery_cooldown_seconds: number;
};

export type ConfigResponse = {
  revision: number;
  config: {
    timezone: string;
    printers: { id: string; name: string; serial: string; exhaust_id: string; indicator_id: string | null }[];
    exhausts: ExhaustConfig[];
    indicators: { id: string; driver: string; led_count: number; brightness: number }[];
  };
};

export type Session = { username: string; csrf_token: string; expires_at?: number };
