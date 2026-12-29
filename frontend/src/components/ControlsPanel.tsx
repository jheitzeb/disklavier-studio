import React, { useEffect, useRef, useState } from 'react'
import QRCode from 'qrcode'
import {
  Power,
  Volume2,
  Music,
  Headphones,
  Gauge,
  ArrowUpDown,
  RefreshCw,
  Wifi,
  Smartphone,
  RotateCcw,
  Hand,
  Sliders,
  Check,
  Copy,
  AlertTriangle,
  Download,
  Minus,
  Plus,
  HardDrive,
} from 'lucide-react'
import type { LibraryStats, NetworkInfo, PianoState, SyncStatus } from '../types'
import { api } from '../api'

const ACOUSTIC_GAMMA = 1.75
function acousticSliderToHw(pct: number): number {
  return Math.round(127 * Math.pow(Math.max(0, Math.min(100, pct)) / 100, ACOUSTIC_GAMMA))
}
function hwToAcousticSlider(hw: number): number {
  return Math.round(100 * Math.pow(Math.max(0, Math.min(127, hw)) / 127, 1 / ACOUSTIC_GAMMA))
}

interface UpdateStatus {
  current_version: string
  current_commit: string
  built_at: string
  is_dev_checkout: boolean
  auto_update: boolean
  checking: boolean
  applying: boolean
  update_available: boolean
  latest_tag: string
  release_name?: string
  release_notes?: string
  latest_updated_at: string
  release_url: string
  last_checked_at: number
  status_message: string
  error: string
}

interface ControlsPanelProps {
  state: PianoState
  sync: SyncStatus
  stats: LibraryStats
  network: NetworkInfo | null
  onNotify: (msg: string) => void
}

export const ControlsPanel: React.FC<ControlsPanelProps> = ({
  state,
  sync,
  stats,
  network,
  onNotify,
}) => {
  const [ipInput, setIpInput] = useState(state.ip || '')
  const [discovering, setDiscovering] = useState(false)
  const [reconnecting, setReconnecting] = useState(false)
  const [discoverError, setDiscoverError] = useState('')
  const [qrDataUrl, setQrDataUrl] = useState('')
  const [copied, setCopied] = useState(false)
  const [localVols, setLocalVols] = useState<PianoState['volumes']>(state.volumes)
  const [updateInfo, setUpdateInfo] = useState<UpdateStatus | null>(null)
  const [storageInfo, setStorageInfo] = useState<{
    on_piano_count: number
    archived_count: number
    total_custom_songs: number
    cache_limit: number
    max_per_folder: number
    folder_count: number
    vault_count: number
    vault_bytes: number
    scratch_bytes: number
  } | null>(null)
  const [checkingUpdate, setCheckingUpdate] = useState(false)
  const [applyingUpdate, setApplyingUpdate] = useState(false)
  const timers = useRef<Record<string, number>>({})
  const volGuards = useRef<Record<string, number>>({})

  useEffect(() => {
    const now = Date.now()
    setLocalVols((prev) => {
      const next = { ...prev }
      ;(Object.keys(state.volumes) as (keyof PianoState['volumes'])[]).forEach((k) => {
        if (now > (volGuards.current[k] || 0)) {
          next[k] = state.volumes[k]
        }
      })
      return next
    })
  }, [state.volumes])

  useEffect(() => {
    fetch('/api/update/status')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) setUpdateInfo(d)
      })
      .catch(() => {})
    fetch('/api/storage/stats')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) setStorageInfo(d)
      })
      .catch(() => {})
  }, [])

  const setVolumeSmooth = (key: keyof PianoState['volumes'], hwVal: number) => {
    const clamped = Math.max(0, Math.min(127, Math.round(hwVal)))
    volGuards.current[key] = Date.now() + 900
    setLocalVols((prev) => ({ ...prev, [key]: clamped }))
    debounced(`vol_${key}`, () => api.setVolume(key, clamped), 60)
  }

  const handleCheckUpdate = async () => {
    setCheckingUpdate(true)
    try {
      const r = await fetch('/api/update/check', { method: 'POST' })
      const d = await r.json()
      setUpdateInfo(d)
      if (d.error) onNotify(d.error)
      else if (d.update_available) onNotify(`Update available (${d.latest_tag || 'latest'}) from GitHub!`)
      else onNotify('Disklavier Studio is up to date.')
    } catch {
      onNotify('Could not check GitHub for updates.')
    } finally {
      setCheckingUpdate(false)
    }
  }

  const handleApplyUpdate = async () => {
    setApplyingUpdate(true)
    try {
      const r = await fetch('/api/update/apply', { method: 'POST' })
      const d = await r.json()
      setUpdateInfo(d)
      if (d.error) {
        onNotify(d.error)
        setApplyingUpdate(false)
      } else {
        onNotify('Downloading update from GitHub and restarting Disklavier Studio...')
      }
    } catch {
      onNotify('Update request failed.')
      setApplyingUpdate(false)
    }
  }

  const handleToggleAutoUpdate = async (enabled: boolean) => {
    try {
      const r = await fetch('/api/update/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ auto_update: enabled }),
      })
      if (r.ok) {
        const d = await r.json()
        setUpdateInfo(d)
      }
    } catch {
      // ignore
    }
  }

  useEffect(() => {
    if (state.ip) setIpInput(state.ip)
  }, [state.ip])

  useEffect(() => {
    if (!network?.url) return
    QRCode.toDataURL(network.url, {
      width: 220,
      margin: 2,
      color: { dark: '#f4f4f5', light: '#12151f' },
    })
      .then(setQrDataUrl)
      .catch(() => {})
  }, [network?.url])

  const debounced = (key: string, fn: () => void, ms = 90) => {
    if (timers.current[key]) window.clearTimeout(timers.current[key])
    timers.current[key] = window.setTimeout(fn, ms)
  }

  const handleDiscover = async () => {
    setDiscovering(true)
    setDiscoverError('')
    try {
      const res = await api.discoverPiano()
      if (res.found) {
        setIpInput(res.ip)
        onNotify(`Found ${res.friendly_name || 'Disklavier'} at ${res.ip} and reconnecting`)
      } else {
        const msg = res.error || 'No Disklavier found on your Wi-Fi network'
        setDiscoverError(msg)
        onNotify(msg)
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Network scan failed'
      setDiscoverError(msg)
      onNotify(msg)
    } finally {
      setDiscovering(false)
    }
  }

  const handleReconnect = async () => {
    setReconnecting(true)
    setDiscoverError('')
    try {
      await api.reconnectPiano()
      onNotify(`Reconnecting to piano at ${state.ip || ipInput}...`)
    } catch (err) {
      onNotify(err instanceof Error ? err.message : 'Reconnect failed')
    } finally {
      setReconnecting(false)
    }
  }

  const handleSaveIp = async (e: React.FormEvent) => {
    e.preventDefault()
    await api.setPianoHost(ipInput)
    onNotify(`Updated piano IP to ${ipInput}`)
  }

  const handleCopyUrl = () => {
    if (!network?.url) return
    navigator.clipboard?.writeText(network.url)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const volumeRows: { key: keyof PianoState['volumes']; label: string; desc: string }[] = [
    { key: 'main_acoustic', label: 'Acoustic Piano Volume', desc: 'Real hammer/key volume' },
    { key: 'main_quiet', label: 'Quiet Mode Volume', desc: 'Digital tone when Quiet is on' },
    { key: 'voice', label: 'Piano Voice', desc: 'Ensemble / piano balance' },
    { key: 'tg', label: 'Accompaniment (TG)', desc: 'Background instruments' },
    { key: 'audio', label: 'Audio Track', desc: 'PianoSoft Plus audio / CD' },
    { key: 'main_headphone', label: 'Headphones', desc: 'Headphone output level' },
    { key: 'mic', label: 'Microphone', desc: 'Mic input level' },
  ]

  const parts: { key: 'left_hand' | 'right_hand' | 'pedal' | 'accompaniment'; label: string }[] = [
    { key: 'left_hand', label: 'Left Hand' },
    { key: 'right_hand', label: 'Right Hand' },
    { key: 'pedal', label: 'Pedals' },
    { key: 'accompaniment', label: 'Accompaniment' },
  ]

  return (
    <div className="space-y-6 pb-8 max-w-5xl">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight text-white">
            Piano Controls & Studio
          </h1>
          <p className="text-sm text-zinc-400 mt-1">
            Live acoustic hardware controls, balance mixer, tempo, transpose, and home network sharing.
          </p>
        </div>

        <button
          type="button"
          onClick={() => api.setPower(state.power === 'on' ? 'standby' : 'on')}
          className={`px-4 py-2.5 rounded-xl font-semibold text-sm flex items-center gap-2 border transition-colors ${
            state.power === 'on'
              ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300 hover:bg-emerald-500/25'
              : 'bg-amber-500/15 border-amber-500/40 text-amber-300 hover:bg-amber-500/25'
          }`}
        >
          <Power size={16} />
          <span>{state.power === 'on' ? 'Piano On (Tap for Standby)' : 'Standby (Tap to Wake)'}</span>
        </button>
      </div>

      {/* Mode + Tempo + Transpose */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 space-y-5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-white font-bold">
              <Music size={18} className="text-emerald-400" />
              <span>Sound Mode</span>
            </div>
            <span className="text-xs text-zinc-400">
              {state.quiet_mode === 'acoustic' ? 'Real moving keys' : 'Silent / speakers'}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <button
              type="button"
              onClick={() => api.setQuietMode('acoustic')}
              className={`p-4 rounded-xl border text-left transition-all ${
                state.quiet_mode === 'acoustic'
                  ? 'bg-emerald-500/15 border-emerald-400 text-white shadow-lg shadow-emerald-500/10'
                  : 'bg-black/25 border-white/10 text-zinc-400 hover:text-white'
              }`}
            >
              <Music size={22} className={state.quiet_mode === 'acoustic' ? 'text-emerald-400 mb-2' : 'mb-2'} />
              <div className="font-bold text-sm">Acoustic Piano</div>
              <div className="text-xs opacity-75 mt-0.5">Live hammers & strings</div>
            </button>
            <button
              type="button"
              onClick={() => api.setQuietMode('quiet')}
              className={`p-4 rounded-xl border text-left transition-all ${
                state.quiet_mode === 'quiet'
                  ? 'bg-indigo-500/20 border-indigo-400 text-white shadow-lg shadow-indigo-500/10'
                  : 'bg-black/25 border-white/10 text-zinc-400 hover:text-white'
              }`}
            >
              <Headphones size={22} className={state.quiet_mode === 'quiet' ? 'text-indigo-400 mb-2' : 'mb-2'} />
              <div className="font-bold text-sm">Quiet Mode</div>
              <div className="text-xs opacity-75 mt-0.5">Digital output / late night</div>
            </button>
          </div>

          {/* Part Cancel toggles */}
          <div className="pt-2 border-t border-white/10">
            <div className="flex items-center gap-2 text-sm font-semibold text-zinc-200 mb-3">
              <Hand size={16} className="text-emerald-400" />
              <span>Active Parts (Part Cancel)</span>
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
              {parts.map((p) => {
                const on = state.playfunc[p.key]
                return (
                  <button
                    key={p.key}
                    type="button"
                    onClick={() => api.setPart(p.key, !on)}
                    className={`px-3 py-2 rounded-xl text-xs font-semibold border transition-colors ${
                      on
                        ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-300'
                        : 'bg-black/30 border-white/10 text-zinc-500 hover:text-zinc-300'
                    }`}
                  >
                    {p.label}: {on ? 'ON' : 'OFF'}
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        {/* Tempo & Transpose */}
        <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 space-y-6">
          <div>
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2 text-white font-bold text-sm">
                <Gauge size={17} className="text-emerald-400" />
                <span>Tempo</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-bold tabular-nums text-emerald-400">
                  {state.playfunc.tempo}%
                </span>
                {state.playfunc.tempo !== 100 && (
                  <button
                    type="button"
                    onClick={() => api.setTempo(100)}
                    className="px-2 py-0.5 rounded-md bg-white/10 hover:bg-white/15 text-xs text-zinc-200 flex items-center gap-1"
                  >
                    <RotateCcw size={11} /> Reset
                  </button>
                )}
              </div>
            </div>
            <input
              type="range"
              min={50}
              max={150}
              value={state.playfunc.tempo}
              onChange={(e) => {
                const v = Number(e.target.value)
                debounced('tempo', () => api.setTempo(v), 60)
              }}
              className="w-full piano-slider"
            />
            <div className="flex justify-between text-[11px] text-zinc-500 mt-1">
              <span>50% Slower</span>
              <span>100% Normal</span>
              <span>150% Faster</span>
            </div>
          </div>

          <div className="pt-3 border-t border-white/10">
            <div className="flex items-center justify-between mb-2">
              <div className="flex items-center gap-2 text-white font-bold text-sm">
                <ArrowUpDown size={17} className="text-emerald-400" />
                <span>Transpose (Key Shift)</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-bold tabular-nums text-emerald-400">
                  {state.playfunc.trans > 0 ? `+${state.playfunc.trans}` : state.playfunc.trans} semitones
                </span>
                {state.playfunc.trans !== 0 && (
                  <button
                    type="button"
                    onClick={() => api.setTranspose(0)}
                    className="px-2 py-0.5 rounded-md bg-white/10 hover:bg-white/15 text-xs text-zinc-200 flex items-center gap-1"
                  >
                    <RotateCcw size={11} /> Reset
                  </button>
                )}
              </div>
            </div>
            <input
              type="range"
              min={-12}
              max={12}
              value={state.playfunc.trans}
              onChange={(e) => {
                const v = Number(e.target.value)
                debounced('trans', () => api.setTranspose(v), 60)
              }}
              className="w-full piano-slider"
            />
            <div className="flex justify-between text-[11px] text-zinc-500 mt-1">
              <span>-12 (-1 Oct)</span>
              <span>0 Original</span>
              <span>+12 (+1 Oct)</span>
            </div>
          </div>
        </div>
      </div>

      {/* Volume & Balance Mixer */}
      <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-white font-bold">
            <Sliders size={18} className="text-emerald-400" />
            <span>Volume & Balance Mixer</span>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-zinc-500 mr-1">Acoustic Presets:</span>
            {[
              { label: 'Softest (0)', val: 0 },
              { label: 'Evening (6)', val: 6 },
              { label: 'Normal (38)', val: 38 },
              { label: 'Concert (90)', val: 90 },
            ].map((p) => (
              <button
                key={p.label}
                type="button"
                onClick={() => setVolumeSmooth('main_acoustic', p.val)}
                className={`px-2.5 py-1 rounded-full text-[11px] font-semibold border transition-colors ${
                  Math.abs(localVols.main_acoustic - p.val) <= 2
                    ? 'bg-emerald-500/20 border-emerald-400/50 text-emerald-300'
                    : 'bg-white/5 border-white/10 text-zinc-300 hover:bg-white/10'
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
        </div>
        <p className="text-[11px] text-zinc-400 leading-relaxed">
          Acoustic volume uses a fine-grained low-end curve so 0-20 is easy to dial in (0 is the softest acoustic hammer strike, not mute). For true whisper-quiet late-night listening, switch to <strong className="text-indigo-300">Quiet Mode</strong> above to engage the hammer rail + digital speakers.
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
          {volumeRows.map((row) => {
            const val = localVols[row.key]
            const isAcousticRow = row.key === 'main_acoustic'
            const sliderVal = isAcousticRow ? hwToAcousticSlider(val) : val
            const sliderMax = isAcousticRow ? 100 : 127
            const step = isAcousticRow && val <= 20 ? 1 : 4
            return (
              <div key={row.key} className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-sm font-medium text-zinc-100">{row.label}</div>
                    <div className="text-[11px] text-zinc-500">{row.desc}</div>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs font-semibold tabular-nums text-zinc-300">
                    <Volume2 size={13} className="text-zinc-500" />
                    <span>{isAcousticRow && val === 0 ? 'Softest (0)' : `${val} / 127`}</span>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setVolumeSmooth(row.key, val - step)}
                    className="w-6 h-6 rounded-full bg-white/8 hover:bg-white/15 text-zinc-300 flex items-center justify-center shrink-0"
                  >
                    <Minus size={12} />
                  </button>
                  <input
                    type="range"
                    min={0}
                    max={sliderMax}
                    value={sliderVal}
                    onChange={(e) => {
                      const raw = Number(e.target.value)
                      setVolumeSmooth(row.key, isAcousticRow ? acousticSliderToHw(raw) : raw)
                    }}
                    className="flex-1 piano-slider"
                  />
                  <button
                    type="button"
                    onClick={() => setVolumeSmooth(row.key, val + step)}
                    className="w-6 h-6 rounded-full bg-white/8 hover:bg-white/15 text-zinc-300 flex items-center justify-center shrink-0"
                  >
                    <Plus size={12} />
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* Share on Home Wi-Fi (QR Code) + Piano Connection & Sync */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 flex flex-col sm:flex-row items-center gap-5">
          {qrDataUrl && (
            <img
              src={qrDataUrl}
              alt="Scan to open Disklavier Studio on your phone"
              className="w-36 h-36 rounded-xl border border-white/10 shrink-0"
            />
          )}
          <div className="space-y-2 text-center sm:text-left min-w-0 flex-1">
            <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-emerald-400">
              <Smartphone size={14} /> Open on Any Phone or iPad
            </div>
            <h3 className="text-lg font-bold text-white">Scan to Control the Piano</h3>
            <p className="text-xs text-zinc-400 leading-relaxed">
              Point any iPhone or iPad camera on your Wi-Fi at this QR code, then tap Share &rarr; Add to Home Screen for a full-screen app experience.
            </p>
            {network?.url && (
              <div className="flex items-center gap-2 pt-1">
                <code className="px-2.5 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-emerald-300 truncate flex-1">
                  {network.url}
                </code>
                <button
                  type="button"
                  onClick={handleCopyUrl}
                  className="px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-xs font-medium text-white flex items-center gap-1 shrink-0"
                >
                  {copied ? <Check size={13} className="text-emerald-400" /> : <Copy size={13} />}
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
            )}
          </div>
        </div>

        <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-white font-bold">
              <Wifi size={18} className={state.connected ? 'text-emerald-400' : 'text-amber-400'} />
              <span>Piano Connection & Library</span>
            </div>
            <span
              className={`px-2.5 py-0.5 rounded-full text-xs font-semibold ${
                state.authenticated
                  ? 'bg-emerald-500/20 text-emerald-300'
                  : 'bg-amber-500/20 text-amber-300'
              }`}
            >
              {state.authenticated
                ? 'Connected'
                : state.scanning || discovering
                ? 'Scanning Wi-Fi...'
                : state.connected
                ? 'Authenticating...'
                : 'Disconnected'}
            </span>
          </div>

          {!state.authenticated && (state.last_error || discoverError) && (
            <div className="rounded-xl bg-amber-500/12 border border-amber-500/30 p-3 flex items-start gap-2.5 text-xs text-amber-200 leading-relaxed">
              <AlertTriangle size={15} className="text-amber-400 shrink-0 mt-0.5" />
              <div className="min-w-0 flex-1">{discoverError || state.last_error}</div>
            </div>
          )}

          <form onSubmit={handleSaveIp} className="flex flex-wrap gap-2">
            <input
              type="text"
              value={ipInput}
              onChange={(e) => setIpInput(e.target.value)}
              placeholder="e.g. 192.168.1.50 (or click Auto-Find)"
              className="flex-1 min-w-[140px] px-3 py-2 rounded-xl bg-black/40 border border-white/15 text-sm text-white focus:outline-none focus:border-emerald-400"
            />
            <button
              type="submit"
              className="px-3 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-xs font-semibold text-white"
            >
              Save IP
            </button>
            <button
              type="button"
              onClick={handleReconnect}
              disabled={reconnecting}
              className="px-3 py-2 rounded-xl bg-white/10 hover:bg-white/15 disabled:opacity-40 text-xs font-semibold text-white"
            >
              {reconnecting ? 'Retrying...' : 'Reconnect'}
            </button>
            <button
              type="button"
              onClick={handleDiscover}
              disabled={discovering || state.scanning}
              className="px-3 py-2 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 disabled:opacity-40 border border-emerald-500/30 text-xs font-semibold text-emerald-300"
            >
              {discovering || state.scanning ? 'Scanning...' : 'Auto-Find'}
            </button>
          </form>

          <p className="text-[11px] text-zinc-500 leading-relaxed">
            Auto-rescan is built in: if the piano&apos;s IP changes or your Mac wakes from sleep, Disklavier Studio automatically scans your Wi-Fi and reconnects.
          </p>

          <div className="pt-3 border-t border-white/10 space-y-2">
            <div className="text-xs text-zinc-300">
              {stats.total_songs.toLocaleString()} songs across {stats.total_albums.toLocaleString()} albums
            </div>
            {sync.running && (
              <div role="status" className="text-xs text-emerald-400">
                {sync.phase === 'albums' ? 'Reading piano libraries...' : `Syncing ${sync.albums_done}/${sync.albums_total} albums...`}
              </div>
            )}
            {!sync.running && sync.error && <p role="status" className="text-xs text-amber-300">{sync.error}</p>}
            <p className="text-xs text-zinc-400">
              Re-scan From/To PC and refresh your library after adding, moving, renaming, or deleting music. Stop playback first.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={sync.running}
                onClick={async () => {
                  try {
                    const result = await api.triggerSync(true)
                    onNotify(result.started ? 'Refreshing piano library' : 'A library sync is already running')
                  } catch (err) {
                    onNotify(err instanceof Error ? err.message : 'Could not refresh piano library')
                  }
                }}
                className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 disabled:opacity-40 text-xs font-semibold text-white flex items-center gap-1.5"
              >
                <RefreshCw size={14} className={sync.running ? 'animate-spin' : ''} />
                Re-Sync Piano Library
              </button>
              <a
                href="/api/library/export.csv"
                className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 text-xs font-semibold text-white flex items-center gap-1.5"
              >
                <Download size={14} /> Export Library CSV
              </a>
            </div>
          </div>
        </div>
      </div>

      {/* Smart Piano Cache & Local Mac MIDI Vault */}
      {storageInfo && (
        <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-white font-bold">
              <HardDrive size={17} className="text-emerald-400" />
              <span>Smart Piano Cache & Mac Vault</span>
            </div>
            <span className="text-[11px] font-semibold px-2.5 py-0.5 rounded-full bg-emerald-500/15 text-emerald-300">
              Auto-Rollover ({storageInfo.max_per_folder}/folder)
            </span>
          </div>

          <p className="text-xs text-zinc-400">
            Converted MIDI is backed up on the host Mac. Open the Mac MIDI Vault from the Disklavier Studio menu to see the files in Finder.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            <div className="rounded-xl bg-white/[0.04] border border-white/8 p-3 space-y-1.5">
              <div className="text-zinc-400">Active on Piano (FromToPC)</div>
              <div className="text-base font-extrabold text-white tabular-nums">
                {storageInfo.on_piano_count} <span className="text-xs font-normal text-zinc-400">/ {storageInfo.cache_limit} cap</span>
              </div>
              <div className="h-1.5 rounded-full bg-white/10 overflow-hidden">
                <div
                  className="h-full bg-emerald-400 rounded-full"
                  style={{ width: `${Math.min(100, Math.round((storageInfo.on_piano_count / Math.max(1, storageInfo.cache_limit)) * 100))}%` }}
                />
              </div>
            </div>

            <div className="rounded-xl bg-white/[0.04] border border-white/8 p-3 space-y-1">
              <div className="text-zinc-400">Mac Local MIDI Vault</div>
              <div className="text-base font-extrabold text-white tabular-nums">
                {storageInfo.vault_count} songs{' '}
                <span className="text-xs font-normal text-zinc-400">
                  ({storageInfo.vault_bytes >= 1024 * 1024
                    ? `${(storageInfo.vault_bytes / 1024 / 1024).toFixed(1)} MB`
                    : `${Math.round(storageInfo.vault_bytes / 1024)} KB`})
                </span>
              </div>
              <div className="text-[11px] text-zinc-500">
                {storageInfo.archived_count > 0
                  ? `${storageInfo.archived_count} archived off-piano (auto-restores on Play)`
                  : 'Cold tracks auto-archive cleanly above cap'}
              </div>
            </div>

            <div className="rounded-xl bg-white/[0.04] border border-white/8 p-3 space-y-1">
              <div className="text-zinc-400">Temp Audio & WAV Stems</div>
              <div className="text-base font-extrabold text-emerald-300 tabular-nums">
                {storageInfo.scratch_bytes < 1024 * 1024
                  ? '0 MB'
                  : `${(storageInfo.scratch_bytes / 1024 / 1024).toFixed(1)} MB`}
              </div>
              <div className="text-[11px] text-zinc-500">Auto-deleted after every YouTube conversion</div>
            </div>
          </div>
        </div>
      )}

      {/* Automatic Updates from GitHub */}
      {updateInfo && (
        <div className="bg-[#131620] border border-white/10 rounded-2xl p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2 text-white font-bold">
              <Download size={17} className="text-emerald-400" />
              <span>App Updates (GitHub)</span>
              <span className="text-[11px] font-mono font-normal px-2 py-0.5 rounded-full bg-white/8 text-zinc-400">
                {updateInfo.current_version} ({updateInfo.current_commit})
              </span>
            </div>
            <p className="text-xs text-zinc-400">
              {updateInfo.error ? (
                <span className="text-amber-300">{updateInfo.error}</span>
              ) : updateInfo.update_available ? (
                <span className="text-emerald-300 font-semibold">
                  New update available ({updateInfo.latest_tag || 'latest'}) from GitHub! All your playlists and library data are preserved.
                </span>
              ) : (
                <span>
                  {updateInfo.status_message || 'Checks jheitzeb/disklavier-studio automatically every 6 hours.'}
                </span>
              )}
            </p>
            {updateInfo.release_notes && (
              <div className="mt-2 rounded-xl bg-black/30 border border-white/8 px-3 py-2 text-[11px] text-zinc-300 space-y-1 max-w-2xl">
                <div className="font-bold uppercase tracking-wider text-[10px] text-emerald-400">
                  What&apos;s New in {updateInfo.latest_tag || updateInfo.current_version}
                </div>
                <div className="whitespace-pre-line leading-relaxed">{updateInfo.release_notes}</div>
              </div>
            )}
            {!updateInfo.is_dev_checkout && (
              <label className="inline-flex items-center gap-2 text-xs text-zinc-300 pt-1 cursor-pointer">
                <input
                  type="checkbox"
                  checked={updateInfo.auto_update}
                  onChange={(e) => handleToggleAutoUpdate(e.target.checked)}
                  className="accent-emerald-500"
                />
                <span>Automatically install updates from GitHub when piano is idle</span>
              </label>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              disabled={checkingUpdate || applyingUpdate}
              onClick={handleCheckUpdate}
              className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 disabled:opacity-40 text-xs font-semibold text-white flex items-center gap-1.5"
            >
              <RefreshCw size={13} className={checkingUpdate ? 'animate-spin' : ''} />
              <span>{checkingUpdate ? 'Checking...' : 'Check for Updates'}</span>
            </button>
            {updateInfo.update_available && !updateInfo.is_dev_checkout && (
              <button
                type="button"
                disabled={applyingUpdate}
                onClick={handleApplyUpdate}
                className="px-4 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-zinc-950 font-bold text-xs flex items-center gap-1.5"
              >
                <Download size={13} />
                <span>{applyingUpdate ? 'Updating...' : 'Update & Restart'}</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
