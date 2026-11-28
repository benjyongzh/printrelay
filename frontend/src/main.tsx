import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { createRoot } from 'react-dom/client';
import { Alert, Badge, Button, Card, Container, Divider, Group, MantineProvider, Modal, NumberInput, Paper, PasswordInput, Progress, SimpleGrid, Skeleton, Stack, Table, Text, Textarea, TextInput, ThemeIcon, Title, createTheme } from '@mantine/core';
import { Notifications, notifications } from '@mantine/notifications';
import { Activity, Fan, LogOut, Printer, RefreshCw, Settings2 } from 'lucide-react';
import { ApiError, getConfig, getSession, getSnapshot, setExhaustMode, signIn, signOut, updateCooldown } from './api';
import type { ConfigResponse, Exhaust, Event, Printer as PrinterState, Session, Snapshot } from './types';
import '@mantine/core/styles.css';
import '@mantine/notifications/styles.css';
import './style.css';

const theme = createTheme({ primaryColor: 'cyan', fontFamily: 'Inter, ui-sans-serif, system-ui, sans-serif', defaultRadius: 'md' });
const errorText = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong';
const statusColor = (good: boolean | null) => good === null ? 'gray' : good ? 'teal' : 'red';
const statusText = (good: boolean | null) => good === null ? 'Checking' : good ? 'Online' : 'Offline';
const shortTime = (value: string) => new Date(value).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
const label = (value: string) => value.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());

function Brand() { return <Group gap="sm"><ThemeIcon size={34} radius="md" variant="light"><Fan size={19}/></ThemeIcon><Text fw={750} size="lg">PrintRelay</Text></Group>; }

function Login({ onLogin }: { onLogin: (session: Session) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try { onLogin(await signIn(username.trim(), password)); }
    catch (failure) { setError(errorText(failure)); setPassword(''); }
    finally { setBusy(false); }
  }
  return <main className="login-screen"><Paper className="login-card" p="xl" radius="lg" withBorder>
    <Brand/><Title order={2} mt="xl">Sign in</Title>
    <form onSubmit={submit}><Stack mt="lg" gap="md">
      {error && <Alert color="red" role="alert">{error}</Alert>}
      <TextInput label="Username" autoComplete="username" autoFocus required value={username} onChange={event => setUsername(event.currentTarget.value)}/>
      <PasswordInput label="Password" autoComplete="current-password" required value={password} onChange={event => setPassword(event.currentTarget.value)}/>
      <Button type="submit" loading={busy} fullWidth mt="xs">Sign in</Button>
    </Stack></form>
  </Paper></main>;
}

function PrinterCard({ name, printer }: { name: string; printer: PrinterState }) {
  const active = ['printing', 'preparing', 'paused'].includes(printer.activity);
  return <Card withBorder p="lg" radius="lg"><Group justify="space-between"><Group gap="sm"><Printer size={20}/><Text fw={650}>{name}</Text></Group><Badge color={active ? 'cyan' : 'gray'} variant="light">{label(printer.activity)}</Badge></Group>
    {printer.progress !== null && <div className="progress"><Group justify="space-between" mb={8}><Text size="sm">Progress</Text><Text size="sm">{Math.round(printer.progress)}%</Text></Group><Progress value={printer.progress}/></div>}
    {printer.fault && <Alert color="orange" mt="md">{printer.fault}</Alert>}
    {printer.last_live && <Text size="xs" c="dimmed" mt="md">Updated {shortTime(printer.last_live)}</Text>}
  </Card>;
}

function ExhaustCard({ id, exhaust, mode, onMode }: { id: string; exhaust: Exhaust; mode: Snapshot['mode']; onMode: (id: string, mode: 'auto' | 'force-on' | 'force-off', reason?: string, minutes?: number) => Promise<void> }) {
  const [opened, setOpened] = useState(false);
  const [reason, setReason] = useState('');
  const [minutes, setMinutes] = useState<string | number>(5);
  const [busy, setBusy] = useState(false);
  async function confirm() {
    setBusy(true);
    try { await onMode(id, 'force-off', reason.trim(), Number(minutes)); setOpened(false); setReason(''); }
    catch { /* Error notification is shown by the dashboard. */ }
    finally { setBusy(false); }
  }
  return <><Card withBorder p="lg" radius="lg"><Group justify="space-between"><Group gap="sm"><Fan size={20}/><Text fw={650}>{id}</Text></Group><Badge variant="light" color={mode === 'observe' ? 'gray' : exhaust.desired_on ? 'cyan' : 'teal'}>{mode === 'observe' ? 'Observe only' : exhaust.desired_on ? 'On required' : 'Off permitted'}</Badge></Group>
    {exhaust.error && <Alert color="red" mt="md">{exhaust.error}</Alert>}
    <Group mt="lg" gap="sm"><Button size="sm" variant={exhaust.override === 'AUTO' ? 'filled' : 'light'} onClick={() => void onMode(id, 'auto').catch(() => {})}>Auto</Button><Button size="sm" variant={exhaust.override === 'FORCE_ON' ? 'filled' : 'light'} onClick={() => void onMode(id, 'force-on').catch(() => {})}>Force on</Button><Button size="sm" color="orange" variant="subtle" onClick={() => setOpened(true)}>Maintenance off</Button></Group>
  </Card><Modal opened={opened} onClose={() => setOpened(false)} title="Maintenance off" centered><Stack><Text size="sm">Temporarily bypasses ventilation demand. Use only during attended maintenance.</Text><Textarea label="Reason" value={reason} onChange={event => setReason(event.currentTarget.value)} maxLength={300} minRows={2}/><NumberInput label="Minutes" min={1} max={15} clampBehavior="strict" value={minutes} onChange={setMinutes}/><Button color="orange" loading={busy} disabled={reason.trim().length < 8 || !Number.isInteger(Number(minutes)) || Number(minutes) < 1 || Number(minutes) > 15} onClick={() => void confirm()}>Confirm</Button></Stack></Modal></>;
}

function EventList({ events }: { events: Event[] }) {
  if (!events.length) return <Text size="sm" c="dimmed">No activity yet.</Text>;
  return <Paper withBorder radius="lg" className="event-table"><Table.ScrollContainer minWidth={460}><Table striped highlightOnHover><Table.Thead><Table.Tr><Table.Th>When</Table.Th><Table.Th>Event</Table.Th><Table.Th>Detail</Table.Th></Table.Tr></Table.Thead><Table.Tbody>{events.map((event, index) => <Table.Tr key={`${event.at}-${index}`}><Table.Td>{shortTime(event.at)}</Table.Td><Table.Td>{label(event.kind)}</Table.Td><Table.Td>{event.detail}</Table.Td></Table.Tr>)}</Table.Tbody></Table></Table.ScrollContainer></Paper>;
}

function Dashboard({ session, onExpired }: { session: Session; onExpired: () => void }) {
  const [page, setPage] = useState<'overview' | 'activity' | 'settings'>('overview');
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [config, setConfig] = useState<ConfigResponse | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string | number>>({});
  const [saving, setSaving] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);
  const reload = useCallback(async () => {
    try { const [state, settings] = await Promise.all([getSnapshot(), getConfig()]); setSnapshot(state); setConfig(settings); }
    catch (error) { if (error instanceof ApiError && error.status === 401) onExpired(); else notifications.show({ color: 'red', message: errorText(error) }); }
  }, [onExpired]);
  useEffect(() => {
    void reload();
    const polling = window.setInterval(() => { if (document.visibilityState === 'visible') void reload(); }, 15000);
    let socket: WebSocket | null = null;
    try { socket = new WebSocket(`wss://${window.location.host}/api/v1/ws`); socket.onmessage = event => { try { setSnapshot(JSON.parse(event.data) as Snapshot); } catch { /* Polling remains available. */ } }; } catch { /* Polling remains available. */ }
    return () => { clearInterval(polling); socket?.close(); };
  }, [reload]);
  async function modeAction(id: string, mode: 'auto' | 'force-on' | 'force-off', reason?: string, minutes?: number) {
    try { await setExhaustMode(session, id, mode, reason, minutes); await reload(); notifications.show({ color: 'teal', message: 'Control updated' }); }
    catch (error) { if (error instanceof ApiError && error.status === 401) onExpired(); notifications.show({ color: 'red', message: errorText(error) }); throw error; }
  }
  async function saveCooldown(id: string, current: number) {
    const minutes = Number(drafts[id] ?? current / 60);
    if (!Number.isInteger(minutes) || minutes < 0 || minutes > 1440 || !config) return;
    setSaving(id);
    try { await updateCooldown(session, config.revision, id, minutes * 60); await reload(); notifications.show({ color: 'teal', message: 'Cooldown updated' }); }
    catch (error) { notifications.show({ color: 'red', message: errorText(error) }); }
    finally { setSaving(null); }
  }
  async function logout() { setSigningOut(true); try { await signOut(session); onExpired(); } catch (error) { notifications.show({ color: 'red', message: errorText(error) }); } finally { setSigningOut(false); } }
  const printers = Object.entries(snapshot?.printers ?? {});
  const exhausts = Object.entries(snapshot?.exhausts ?? {});
  const names = new Map(config?.config.printers.map(printer => [printer.id, printer.name]) ?? []);
  const hasSettings = Boolean(config?.config.exhausts.length);
  return <main className="app"><header className="topbar"><Container size="lg"><Group justify="space-between"><Brand/><Group gap="xs"><Badge color={snapshot?.mode === 'armed' ? 'teal' : 'gray'} variant="light">{snapshot?.mode === 'armed' ? 'Armed' : 'Observe mode'}</Badge><Button variant="subtle" color="gray" size="sm" leftSection={<LogOut size={16}/>} loading={signingOut} onClick={() => void logout()}>Sign out</Button></Group></Group></Container></header>
    <Container size="lg" className="content"><Group justify="space-between" mb="lg"><Title order={1} size="h2">{page === 'overview' ? 'Overview' : page === 'activity' ? 'Activity' : 'Settings'}</Title><Button variant="subtle" size="sm" leftSection={<RefreshCw size={16}/>} onClick={() => void reload()}>Refresh</Button></Group>
      <Group gap="xs" mb="xl"><Button size="sm" variant={page === 'overview' ? 'light' : 'subtle'} onClick={() => setPage('overview')}>Overview</Button><Button size="sm" variant={page === 'activity' ? 'light' : 'subtle'} leftSection={<Activity size={15}/>} onClick={() => setPage('activity')}>Activity</Button>{hasSettings && <Button size="sm" variant={page === 'settings' ? 'light' : 'subtle'} leftSection={<Settings2 size={15}/>} onClick={() => setPage('settings')}>Settings</Button>}</Group>
      {!snapshot ? <Skeleton h={220} radius="lg"/> : page === 'overview' ? <Stack gap="xl">
        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md"><Paper withBorder p="md" radius="lg"><Text size="sm" c="dimmed">Bambuddy</Text><Badge mt="xs" variant="light" color={statusColor(snapshot.bambuddy_reachable)}>{statusText(snapshot.bambuddy_reachable)}</Badge></Paper><Paper withBorder p="md" radius="lg"><Text size="sm" c="dimmed">MQTT</Text><Badge mt="xs" variant="light" color={statusColor(snapshot.mqtt_connected)}>{statusText(snapshot.mqtt_connected)}</Badge></Paper><Paper withBorder p="md" radius="lg"><Text size="sm" c="dimmed">Mapped printers</Text><Text fw={700} size="xl" mt="xs">{printers.length}</Text></Paper></SimpleGrid>
        <section><Title order={2} size="h3" mb="md">Printers</Title>{printers.length ? <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">{printers.map(([id, printer]) => <PrinterCard key={id} name={names.get(id) ?? id} printer={printer}/>)}</SimpleGrid> : <Paper withBorder p="xl" radius="lg"><Group align="flex-start"><ThemeIcon variant="light" size={38}><Printer size={19}/></ThemeIcon><div><Text fw={650}>No printers mapped</Text><Text c="dimmed" size="sm" mt={3}>Add a printer in Bambuddy, then map it in PrintRelay.</Text><Button component="a" href="https://bambuddy.home.arpa" target="_blank" rel="noreferrer" variant="subtle" size="sm" px={0} mt="sm">Open Bambuddy</Button></div></Group></Paper>}</section>
        {exhausts.length > 0 && <section><Title order={2} size="h3" mb="md">Exhaust</Title><SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">{exhausts.map(([id, exhaust]) => <ExhaustCard key={id} id={id} exhaust={exhaust} mode={snapshot.mode} onMode={modeAction}/>)}</SimpleGrid></section>}
        {snapshot.events.length > 0 && <section><Group justify="space-between" mb="md"><Title order={2} size="h3">Recent activity</Title><Button size="xs" variant="subtle" onClick={() => setPage('activity')}>View all</Button></Group><EventList events={snapshot.events.slice(0, 5)}/></section>}
      </Stack> : page === 'activity' ? <EventList events={snapshot.events}/> : <Stack gap="md">{config?.config.exhausts.map(exhaust => <Card withBorder p="lg" radius="lg" key={exhaust.id}><Group gap="sm" mb="md"><Fan size={19}/><Text fw={650}>{exhaust.id} cooldown</Text></Group><NumberInput label="Minutes after a print" min={0} max={1440} clampBehavior="strict" disabled={snapshot.mode !== 'observe'} value={drafts[exhaust.id] ?? exhaust.cooldown_seconds / 60} onChange={value => setDrafts(previous => ({ ...previous, [exhaust.id]: value }))}/><Divider my="md"/><Button size="sm" loading={saving === exhaust.id} disabled={snapshot.mode !== 'observe' || Number(drafts[exhaust.id] ?? exhaust.cooldown_seconds / 60) === exhaust.cooldown_seconds / 60} onClick={() => void saveCooldown(exhaust.id, exhaust.cooldown_seconds)}>Save</Button></Card>)}</Stack>}
    </Container></main>;
}

function Root() {
  const [session, setSession] = useState<Session | null | 'loading'>('loading');
  const onExpired = useCallback(() => setSession(null), []);
  useEffect(() => { getSession().then(setSession).catch(() => setSession(null)); }, []);
  return <MantineProvider theme={theme} defaultColorScheme="dark"><Notifications position="top-right"/>{session === 'loading' ? <div className="login-screen"><Skeleton h={280} w={400} radius="lg"/></div> : session ? <Dashboard session={session} onExpired={onExpired}/> : <Login onLogin={setSession}/>}</MantineProvider>;
}
createRoot(document.getElementById('root')!).render(<Root/>);
