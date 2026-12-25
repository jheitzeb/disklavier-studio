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
} from 'lucide-react'
import type { LibraryStats, NetworkInfo, PianoState, SyncStatus } from '../types'
import { api } from '../api'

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
  const timers = useRef<Record<string, number>>({})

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
      <div className="bg-[#131620] border border-white/10 rounded-2xl p-5">
        <div className="flex items-center gap-2 text-white font-bold mb-4">
          <Sliders size={18} className="text-emerald-400" />
          <span>Volume & Balance Mixer</span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-x-8 gap-y-4">
          {volumeRows.map((row) => {
            const val = state.volumes[row.key]
            return (
              <div key={row.key} className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <div>
                    <div className="text-sm font-medium text-zinc-100">{row.label}</div>
                    <div className="text-[11px] text-zinc-500">{row.desc}</div>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs font-semibold tabular-nums text-zinc-300">
                    <Volume2 size={13} className="text-zinc-500" />
                    <span>{Math.round((val / 127) * 100)}%</span>
                  </div>
                </div>
                <input
                  type="range"
                  min={0}
                  max={127}
                  value={val}
                  onChange={(e) => {
                    const v = Number(e.target.value)
                    debounced(`vol_${row.key}`, () => api.setVolume(row.key, v), 70)
                  }}
                  className="w-full piano-slider"
                />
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

          <div className="pt-2 border-t border-white/10 flex items-center justify-between gap-3">
            <div className="text-xs text-zinc-400">
              <div className="text-zinc-200 font-semibold">
                {stats.total_songs.toLocaleString()} songs across {stats.total_albums.toLocaleString()} albums
              </div>
              {sync.running ? (
                <div className="text-emerald-400 mt-0.5">
                  Syncing {sync.albums_done}/{sync.albums_total} albums ({sync.songs_synced.toLocaleString()} songs)...
                </div>
              ) : (
                <div className="mt-0.5">Cached locally for instant fuzzy search</div>
              )}
            </div>

            <button
              type="button"
              disabled={sync.running}
              onClick={async () => {
                await api.triggerSync(true)
                onNotify('Started full library re-sync from your Disklavier')
              }}
              className="px-3.5 py-2 rounded-xl bg-white/10 hover:bg-white/15 disabled:opacity-40 text-xs font-semibold text-white flex items-center gap-1.5 shrink-0"
            >
              <RefreshCw size={14} className={sync.running ? 'animate-spin' : ''} />
              <span>Re-Sync</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
