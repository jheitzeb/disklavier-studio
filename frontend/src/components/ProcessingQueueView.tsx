import React, { useEffect, useMemo, useState } from 'react'
import {
  Activity,
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  Download,
  ListPlus,
  Loader2,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Sparkles,
  Terminal,
  Trash2,
  X,
  Youtube,
} from 'lucide-react'

export interface YouTubeJob {
  id: string
  url: string
  source_filename?: string
  can_retry?: boolean
  title: string
  artist: string
  composer: string
  solo?: boolean
  target_folder?: string
  mac_only?: boolean
  status: string
  stage?: string
  progress: number
  message: string
  midi_filename: string
  song_uid: string
  needs_index?: boolean
  thumbnail?: string
  duration_sec?: number
  queue_position?: number
  created_at: number
  started_at?: number
  finished_at: number
  error: string
  logs?: string[]
}

export interface ToolkitInstallState {
  status: 'idle' | 'installing' | 'done' | 'failed'
  progress: number
  message: string
  error: string
  logs: string[]
  available: boolean
}

interface ProcessingQueueViewProps {
  jobs: YouTubeJob[]
  installState: ToolkitInstallState | null
  currentSongUid?: string
  isPlaying?: boolean
  onJobsChanged: (jobs: YouTubeJob[]) => void
  onInstallStateChanged: (state: ToolkitInstallState) => void
  onPlaySongUid: (uid: string) => void
  onAddToQueueUid: (uid: string) => void
  onLibraryChanged: () => void
  onNotify: (msg: string) => void
}

const ACTIVE_STATUSES = new Set(['downloading', 'separating', 'transcribing', 'refining', 'packaging', 'uploading'])

const PIPELINE_STEPS: { id: string; label: string; shortLabel: string }[] = [
  { id: 'downloading', label: 'Downloading', shortLabel: 'Download' },
  { id: 'separating', label: 'Stemming (Demucs)', shortLabel: 'Stemming' },
  { id: 'transcribing', label: 'Transcribing (Transkun)', shortLabel: 'Transcribe' },
  { id: 'refining', label: 'Refining (Kong)', shortLabel: 'Refine' },
  { id: 'packaging', label: 'Disklavier Format', shortLabel: 'Mark IV' },
  { id: 'uploading', label: 'Sending to Piano', shortLabel: 'Upload' },
]

function stepIndex(status: string): number {
  const idx = PIPELINE_STEPS.findIndex((s) => s.id === status)
  if (idx >= 0) return idx
  if (status === 'done') return PIPELINE_STEPS.length
  return -1
}

function formatElapsed(start?: number, end?: number, nowSec?: number): string {
  if (!start || start <= 0) return ''
  const finish = end && end > 0 ? end : nowSec || Date.now() / 1000
  const sec = Math.max(0, Math.floor(finish - start))
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return m > 0 ? `${m}m ${s}s` : `${s}s`
}

function formatTimeAgo(ts?: number): string {
  if (!ts || ts <= 0) return ''
  const diff = Math.max(0, Math.floor(Date.now() / 1000 - ts))
  if (diff < 60) return 'just now'
  if (diff < 3600) return `${Math.floor(diff / 60)}m ago`
  if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`
  return new Date(ts * 1000).toLocaleDateString()
}

function countUrls(raw: string): number {
  const lines = raw
    .replace(/,/g, '\n')
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean)
  return lines.length
}

export const ProcessingQueueView: React.FC<ProcessingQueueViewProps> = ({
  jobs,
  installState,
  currentSongUid,
  isPlaying = false,
  onJobsChanged,
  onInstallStateChanged,
  onPlaySongUid,
  onAddToQueueUid,
  onLibraryChanged,
  onNotify,
}) => {
  const [urlInput, setUrlInput] = useState('')
  const [title, setTitle] = useState('')
  const [artist, setArtist] = useState('')
  const [composer, setComposer] = useState('')
  const [solo, setSolo] = useState(false)
  const [showMetaFields, setShowMetaFields] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [expandedLogs, setExpandedLogs] = useState<Record<string, boolean>>({})
  const [showInstallLogs, setShowInstallLogs] = useState(false)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [indexing, setIndexing] = useState(false)
  const [syncingJobId, setSyncingJobId] = useState<string | null>(null)
  const [confirmAbortJob, setConfirmAbortJob] = useState<{ job: YouTubeJob; isActive: boolean } | null>(null)
  const [aborting, setAborting] = useState(false)
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000)

  const available = Boolean(installState?.available)
  const installing = installState?.status === 'installing'

  const activeJobs = useMemo(() => jobs.filter((j) => ACTIVE_STATUSES.has(j.status)), [jobs])
  const queuedJobs = useMemo(
    () =>
      jobs
        .filter((j) => j.status === 'queued')
        .sort((a, b) => (a.queue_position || 999) - (b.queue_position || 999)),
    [jobs]
  )
  const historyJobs = useMemo(
    () => jobs.filter((j) => j.status === 'done' || j.status === 'failed' || j.status === 'cancelled'),
    [jobs]
  )

  useEffect(() => {
    fetch('/api/youtube/status')
      .then((r) => r.json())
      .then((d) => {
        if (d.jobs) onJobsChanged(d.jobs)
        if (d.install) onInstallStateChanged(d.install)
      })
      .catch(() => {})
  }, [])

  // Live 1s elapsed timer while any job is running
  useEffect(() => {
    if (activeJobs.length === 0 && !installing) return
    const t = window.setInterval(() => setNowSec(Date.now() / 1000), 1000)
    return () => window.clearInterval(t)
  }, [activeJobs.length, installing])

  const urlCount = countUrls(urlInput)

  const handleInstallEngine = async () => {
    setShowInstallLogs(true)
    try {
      const res = await fetch('/api/youtube/install', { method: 'POST' })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Install failed to start')
      onInstallStateChanged(data)
      onNotify('Started local transcription engine setup')
    } catch (err: any) {
      onNotify(err.message || 'Could not start setup')
    }
  }

  const handlePreview = async () => {
    if (!urlInput.trim() || previewing) return
    setPreviewing(true)
    try {
      const res = await fetch('/api/youtube/preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: urlInput.trim() }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Could not read YouTube link')
      if (data.title) setTitle(data.title)
      if (data.artist) setArtist(data.artist)
      if (data.composer) setComposer(data.composer)
      setShowMetaFields(true)
      onNotify(`Found: ${data.title}`)
    } catch (err: any) {
      onNotify(err.message || 'Could not preview video')
    } finally {
      setPreviewing(false)
    }
  }

  const handleQueueSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!urlInput.trim() || submitting) return
    setSubmitting(true)
    try {
      if (urlCount > 1) {
        const res = await fetch('/api/youtube/add-batch', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ urls: urlInput, solo }),
        })
        const data = await res.json()
        if (!res.ok) throw new Error(data.detail || 'Could not queue videos')
        const created: YouTubeJob[] = data.jobs || []
        const ids = new Set(created.map((j) => j.id))
        onJobsChanged([...created.reverse(), ...jobs.filter((j) => !ids.has(j.id))])
        onNotify(`Queued ${created.length} YouTube videos for piano transcription`)
      } else {
        const res = await fetch('/api/youtube/add', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            url: urlInput.trim(),
            title: title.trim(),
            artist: artist.trim(),
            composer: composer.trim(),
            solo,
          }),
        })
        const data = await res.json()
        if (!res.ok) throw new Error(data.detail || 'Could not queue video')
        onJobsChanged([data, ...jobs.filter((j) => j.id !== data.id)])
        onNotify('Added to processing queue!')
      }
      setUrlInput('')
      setTitle('')
      setArtist('')
      setComposer('')
    } catch (err: any) {
      onNotify(err.message || 'Could not add to queue')
    } finally {
      setSubmitting(false)
    }
  }

  const handleRetry = async (jobId: string) => {
    try {
      const res = await fetch(`/api/youtube/jobs/${jobId}/retry`, { method: 'POST' })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Retry failed')
      onJobsChanged([data, ...jobs.filter((j) => j.id !== data.id)])
      onNotify('Re-queued for transcription')
    } catch (err: any) {
      onNotify(err.message || 'Retry failed')
    }
  }

  const handleCancelOrDelete = async (jobId: string) => {
    try {
      const res = await fetch(`/api/youtube/jobs/${jobId}?remove=true`, { method: 'DELETE' })
      const data = await res.json()
      if (res.ok && data.jobs) {
        onJobsChanged(data.jobs)
      }
    } catch {
      // ignore
    }
  }

  const handleConfirmedAbort = async () => {
    if (!confirmAbortJob) return
    setAborting(true)
    try {
      const res = await fetch(`/api/youtube/jobs/${confirmAbortJob.job.id}?remove=true`, { method: 'DELETE' })
      const data = await res.json()
      if (res.ok && data.jobs) {
        onJobsChanged(data.jobs)
        onNotify(
          confirmAbortJob.isActive
            ? `Aborted "${confirmAbortJob.job.title || 'video'}" and cleaned up temp files`
            : `Removed "${confirmAbortJob.job.title || 'video'}" from queue`
        )
      }
      setConfirmAbortJob(null)
    } catch {
      onNotify('Could not abort job')
    } finally {
      setAborting(false)
    }
  }

  const formatVideoLength = (sec?: number) => {
    if (!sec || sec <= 0) return ''
    const h = Math.floor(sec / 3600)
    const m = Math.floor((sec % 3600) / 60)
    const s = Math.floor(sec % 60)
    if (h > 0) return `${h}h ${m}m`
    return `${m}m ${s.toString().padStart(2, '0')}s`
  }

  const handleClearHistory = async () => {
    try {
      const res = await fetch('/api/youtube/jobs/clear-history', { method: 'POST' })
      const data = await res.json()
      if (res.ok && data.jobs) {
        onJobsChanged(data.jobs)
        onNotify('Cleared finished history')
      }
    } catch {
      // ignore
    }
  }

  const handleFinishIndex = async () => {
    setIndexing(true)
    try {
      const res = await fetch('/api/upload/finish-index', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stop_if_playing: true }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Indexing failed')
      onLibraryChanged()
      onNotify(data.message || 'Piano library updated!')
    } catch (err: any) {
      onNotify(err.message || 'Indexing failed')
    } finally {
      setIndexing(false)
    }
  }

  const handleSyncAndPlay = async (job: YouTubeJob, playAfter = true) => {
    setSyncingJobId(job.id)
    try {
      const res = await fetch(`/api/youtube/jobs/${job.id}/sync`, { method: 'POST' })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Could not sync song from piano')
      if (data.job) {
        onJobsChanged(jobs.map((j) => (j.id === job.id ? data.job : j)))
      }
      onLibraryChanged()
      if (data.song_uid) {
        if (playAfter) {
          onPlaySongUid(data.song_uid)
        } else {
          onAddToQueueUid(data.song_uid)
        }
      } else {
        onNotify('Synced piano library, but song was not found yet. If the piano is playing, stop playback and try again.')
      }
    } catch (err: any) {
      onNotify(err.message || 'Could not sync from piano')
    } finally {
      setSyncingJobId(null)
    }
  }

  const handleSendToPiano = async (job: YouTubeJob) => {
    setSyncingJobId(job.id)
    try {
      const res = await fetch(`/api/youtube/jobs/${job.id}/send-to-piano`, { method: 'POST' })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Could not send MIDI to the piano')
      onJobsChanged(jobs.map((item) => (item.id === job.id ? data : item)))
      onNotify(data.message)
    } catch (err) {
      onNotify(err instanceof Error ? err.message : 'Could not send MIDI to the piano')
    } finally {
      setSyncingJobId(null)
    }
  }

  const copyJobLog = (job: YouTubeJob) => {
    const text = [
      `Title: ${job.title || job.url}`,
      job.source_filename ? `File: ${job.source_filename}` : `URL: ${job.url}`,
      `Status: ${job.status}`,
      job.error ? `Error:\n${job.error}` : '',
      job.logs?.length ? `\nLogs:\n${job.logs.join('\n')}` : '',
    ]
      .filter(Boolean)
      .join('\n')
    navigator.clipboard?.writeText(text)
    setCopiedId(job.id)
    setTimeout(() => setCopiedId(null), 1800)
  }

  const toggleLogs = (id: string) => {
    setExpandedLogs((prev) => ({ ...prev, [id]: !prev[id] }))
  }

  return (
    <div className="space-y-5 pb-32 sm:pb-12 max-w-4xl">
      {/* Header + live counters */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl sm:text-2xl font-extrabold text-white flex items-center gap-2">
            <Activity size={22} className="text-emerald-400" />
            <span>Processing Queue</span>
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Track local piano transcription and upload to your Disklavier for audio files, videos, and YouTube links.
          </p>
        </div>

        <div className="flex items-center gap-1.5 text-[11px] font-semibold">
          {activeJobs.length > 0 && (
            <span className="px-2.5 py-1 rounded-full bg-emerald-500/20 text-emerald-300 flex items-center gap-1.5">
              <Loader2 size={11} className="animate-spin" /> {activeJobs.length} Processing
            </span>
          )}
          {queuedJobs.length > 0 && (
            <span className="px-2.5 py-1 rounded-full bg-white/10 text-zinc-200">
              {queuedJobs.length} Queued
            </span>
          )}
          <span className="px-2.5 py-1 rounded-full bg-white/6 text-zinc-400">
            {historyJobs.length} History
          </span>
        </div>
      </div>

      {/* One-time local installer card when engine is not yet installed */}
      {!available && (
        <div className="bg-[#18181b] border border-emerald-500/30 rounded-2xl p-4 sm:p-5 space-y-3">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1 max-w-xl">
              <div className="text-sm font-bold text-white flex items-center gap-2">
                <Download size={16} className="text-emerald-400" />
                <span>Local Transcription Engine</span>
              </div>
              <p className="text-xs text-zinc-300 leading-relaxed">
                Install the free open-source piano transcription models (Demucs + Transkun + Kong + yt-dlp + ffmpeg) directly onto this Mac. Takes about 2-3 minutes once (~2 GB disk), then runs locally forever with zero API keys or fees.
              </p>
            </div>

            <button
              type="button"
              disabled={installing}
              onClick={handleInstallEngine}
              className="px-4 py-2 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-zinc-950 font-bold text-xs flex items-center gap-1.5 shrink-0"
            >
              {installing ? <Loader2 size={14} className="animate-spin" /> : <Download size={14} />}
              <span>{installing ? 'Installing...' : installState?.status === 'failed' ? 'Retry Setup' : 'Install Transcription Engine'}</span>
            </button>
          </div>

          {(installing || installState?.status === 'failed' || (installState?.logs && installState.logs.length > 0)) && (
            <div className="space-y-2 pt-1">
              <div className="flex items-center justify-between text-xs">
                <span className={installState?.status === 'failed' ? 'text-rose-300 font-medium' : 'text-emerald-300 font-medium'}>
                  {installState?.message || 'Preparing...'}
                </span>
                <span className="text-zinc-400 tabular-nums">{installState?.progress || 0}%</span>
              </div>
              <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                <div
                  className={`h-full transition-all duration-300 ${
                    installState?.status === 'failed' ? 'bg-rose-500' : 'bg-emerald-400'
                  }`}
                  style={{ width: `${Math.max(4, installState?.progress || 0)}%` }}
                />
              </div>

              {installState?.error && (
                <div className="rounded-lg bg-rose-500/12 border border-rose-500/30 p-2.5 text-xs text-rose-200 whitespace-pre-wrap break-words">
                  {installState.error}
                </div>
              )}

              {installState?.logs && installState.logs.length > 0 && (
                <div>
                  <button
                    type="button"
                    onClick={() => setShowInstallLogs((v) => !v)}
                    className="text-[11px] font-semibold text-zinc-400 hover:text-white flex items-center gap-1"
                  >
                    <Terminal size={12} />
                    <span>{showInstallLogs ? 'Hide Setup Log' : 'Inspect Setup Log'}</span>
                    {showInstallLogs ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                  </button>
                  {showInstallLogs && (
                    <pre className="mt-2 max-h-48 overflow-y-auto rounded-xl bg-black/60 border border-white/10 p-3 text-[11px] leading-relaxed text-zinc-300 font-mono whitespace-pre-wrap break-words">
                      {installState.logs.join('\n')}
                    </pre>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* Multi-URL Queue Form */}
      <form onSubmit={handleQueueSubmit} className="bg-[#18181b] border border-white/8 rounded-2xl p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="text-xs font-bold uppercase tracking-wider text-zinc-400 flex items-center gap-1.5">
            <Youtube size={14} className="text-emerald-400" />
            <span>Add YouTube Link(s) to Queue</span>
          </div>
          {urlCount <= 1 && (
            <button
              type="button"
              disabled={!urlInput.trim() || previewing || !available}
              onClick={handlePreview}
              className="px-2.5 py-1 rounded-lg bg-white/10 hover:bg-white/15 disabled:opacity-40 text-[11px] font-semibold text-white"
            >
              {previewing ? 'Reading...' : 'Auto-Fill Title'}
            </button>
          )}
        </div>

        <textarea
          rows={urlCount > 1 ? Math.min(6, urlCount + 1) : 2}
          value={urlInput}
          onChange={(e) => setUrlInput(e.target.value)}
          placeholder={'Paste one or more YouTube links (one per line)...\nhttps://www.youtube.com/watch?v=...'}
          className="w-full px-3 py-2.5 rounded-xl bg-[#121215] border border-white/10 text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400 resize-y"
        />

        {urlCount <= 1 && (showMetaFields || title || artist || composer) && (
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Song title (optional)"
              className="px-3 py-2 rounded-lg bg-[#121215] border border-white/10 text-xs text-white placeholder-zinc-500"
            />
            <input
              type="text"
              value={artist}
              onChange={(e) => setArtist(e.target.value)}
              placeholder="Performer (optional)"
              className="px-3 py-2 rounded-lg bg-[#121215] border border-white/10 text-xs text-white placeholder-zinc-500"
            />
            <input
              type="text"
              value={composer}
              onChange={(e) => setComposer(e.target.value)}
              placeholder="Composer (optional)"
              className="px-3 py-2 rounded-lg bg-[#121215] border border-white/10 text-xs text-white placeholder-zinc-500"
            />
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
              <input
                type="checkbox"
                checked={solo}
                onChange={(e) => setSolo(e.target.checked)}
                className="accent-emerald-500"
              />
              <span>Solo piano video (skips stemming, faster)</span>
            </label>

            {urlCount <= 1 && !showMetaFields && (
              <button
                type="button"
                onClick={() => setShowMetaFields(true)}
                className="text-[11px] text-zinc-400 hover:text-zinc-200 underline"
              >
                Custom title/composer
              </button>
            )}
          </div>

          <button
            type="submit"
            disabled={!available || !urlInput.trim() || submitting}
            className="px-4 py-2 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-zinc-950 font-bold text-xs flex items-center gap-1.5"
          >
            <Sparkles size={14} />
            <span>
              {submitting
                ? 'Adding...'
                : urlCount > 1
                ? `Queue ${urlCount} Videos`
                : 'Add to Queue'}
            </span>
          </button>
        </div>
      </form>

      {/* ==================== IN PROGRESS ==================== */}
      {activeJobs.length > 0 && (
        <section className="space-y-2.5">
          <h2 className="text-xs font-bold uppercase tracking-wider text-emerald-400">In Progress Now</h2>
          {activeJobs.map((job) => {
            const curIdx = stepIndex(job.status)
            const logsOpen = Boolean(expandedLogs[job.id])
            return (
              <div
                key={job.id}
                className="bg-[#18181b] border border-emerald-500/35 rounded-2xl p-4 space-y-3.5 shadow-lg shadow-emerald-500/5"
              >
                <div className="flex items-start gap-3">
                  {job.thumbnail ? (
                    <img
                      src={job.thumbnail}
                      alt=""
                      className="w-14 h-14 rounded-lg object-cover bg-black/40 shrink-0"
                    />
                  ) : (
                    <div className="w-12 h-12 rounded-lg bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center shrink-0">
                      <Loader2 size={20} className="animate-spin text-emerald-400" />
                    </div>
                  )}

                  <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                      <div className="text-sm font-bold text-white truncate">{job.title || job.url}</div>
                      <span className="text-xs font-bold tabular-nums text-emerald-400 shrink-0">
                        {job.progress}%
                      </span>
                    </div>
                    <div className="text-xs text-emerald-300 font-medium mt-0.5 break-words">{job.message}</div>
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-400 mt-1">
                      {job.artist && <span>{job.artist}</span>}
                      {job.duration_sec ? (
                        <span className={job.duration_sec > 1500 ? 'text-amber-300 font-semibold' : ''}>
                          Length {formatVideoLength(job.duration_sec)}
                        </span>
                      ) : null}
                      {job.started_at ? (
                        <span className="inline-flex items-center gap-1 tabular-nums">
                          <Clock size={11} /> Elapsed {formatElapsed(job.started_at, 0, nowSec)}
                        </span>
                      ) : null}
                      {job.solo && <span className="px-1.5 py-0.5 rounded bg-white/8 text-zinc-300">Solo</span>}
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => setConfirmAbortJob({ job, isActive: true })}
                    title="Abort and delete this job"
                    className="px-2.5 py-1.5 rounded-full bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/35 text-rose-300 text-xs font-semibold flex items-center gap-1 shrink-0"
                  >
                    <X size={13} />
                    <span>Abort</span>
                  </button>
                </div>

                {job.duration_sec && job.duration_sec > 1500 ? (
                  <div className="rounded-xl bg-amber-500/12 border border-amber-500/30 px-3 py-2 text-xs text-amber-200 flex items-center justify-between gap-2">
                    <span>
                      Long recording ({formatVideoLength(job.duration_sec)}). Transcription may take a while.
                    </span>
                  </div>
                ) : null}

                {/* Progress bar */}
                <div className="h-1.5 w-full rounded-full bg-white/10 overflow-hidden">
                  <div
                    className="h-full bg-emerald-400 transition-all duration-500"
                    style={{ width: `${Math.max(5, job.progress)}%` }}
                  />
                </div>

                {/* 6-step pipeline visualization */}
                <div className="grid grid-cols-3 sm:grid-cols-6 gap-1.5">
                  {PIPELINE_STEPS.map((st, idx) => {
                    const skipped = job.solo && st.id === 'separating'
                    const done = curIdx > idx
                    const active = curIdx === idx
                    return (
                      <div
                        key={st.id}
                        className={`rounded-lg px-2 py-1.5 border text-[11px] font-semibold flex items-center gap-1.5 ${
                          skipped
                            ? 'bg-white/[0.02] border-white/6 text-zinc-600 line-through'
                            : active
                            ? 'bg-emerald-500/18 border-emerald-400/50 text-emerald-200'
                            : done
                            ? 'bg-emerald-500/10 border-emerald-500/20 text-emerald-400'
                            : 'bg-white/[0.02] border-white/6 text-zinc-500'
                        }`}
                      >
                        {active ? (
                          <Loader2 size={11} className="animate-spin shrink-0 text-emerald-400" />
                        ) : done && !skipped ? (
                          <Check size={11} className="shrink-0 text-emerald-400" />
                        ) : (
                          <span className="w-2 h-2 rounded-full bg-current opacity-35 shrink-0" />
                        )}
                        <span className="truncate">
                          {job.source_filename && st.id === 'downloading' ? 'Decode' : st.shortLabel}
                        </span>
                      </div>
                    )
                  })}
                </div>

                {/* Live logs toggle */}
                <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
                  <button
                    type="button"
                    onClick={() => toggleLogs(job.id)}
                    className="text-[11px] font-semibold text-zinc-400 hover:text-white flex items-center gap-1 shrink-0"
                  >
                    <Terminal size={12} />
                    <span>{logsOpen ? 'Hide Live Logs' : 'Inspect Live Logs'}</span>
                    {logsOpen ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
                  </button>
                  {job.logs && job.logs.length > 0 && !logsOpen && (
                    <span className="text-[11px] text-zinc-500 font-mono truncate max-w-full sm:max-w-[60%]">
                      {job.logs[job.logs.length - 1]}
                    </span>
                  )}
                </div>

                {logsOpen && (
                  <pre className="max-h-52 overflow-y-auto rounded-xl bg-black/60 border border-white/10 p-3 text-[11px] leading-relaxed text-zinc-300 font-mono whitespace-pre-wrap break-words">
                    {(job.logs || []).join('\n') || 'Waiting for output...'}
                  </pre>
                )}
              </div>
            )
          })}
        </section>
      )}

      {/* ==================== WAITING IN QUEUE ==================== */}
      {queuedJobs.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-xs font-bold uppercase tracking-wider text-zinc-400">
            Waiting in Queue ({queuedJobs.length})
          </h2>
          <div className="space-y-1.5">
            {queuedJobs.map((job, idx) => (
              <div
                key={job.id}
                className="bg-[#18181b] border border-white/8 rounded-xl px-3.5 py-2.5 flex items-center gap-3"
              >
                <span className="w-6 h-6 rounded-full bg-white/8 text-zinc-300 text-xs font-bold flex items-center justify-center shrink-0">
                  {job.queue_position || idx + 1}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-semibold text-white truncate">{job.title || job.url}</div>
                  <div className="text-[11px] text-zinc-400 truncate">
                    Waiting in queue {job.solo ? '· Solo piano' : ''}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => setConfirmAbortJob({ job, isActive: false })}
                  title="Remove from queue"
                  className="px-2.5 py-1 rounded-full bg-white/8 hover:bg-rose-500/20 text-zinc-300 hover:text-rose-300 text-[11px] font-semibold flex items-center gap-1 shrink-0"
                >
                  <Trash2 size={12} />
                  <span>Remove</span>
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* ==================== HISTORY ==================== */}
      <section className="space-y-2.5">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-bold uppercase tracking-wider text-zinc-400">
            History ({historyJobs.length})
          </h2>
          {historyJobs.length > 0 && (
            <button
              type="button"
              onClick={handleClearHistory}
              className="text-[11px] font-semibold text-zinc-400 hover:text-white"
            >
              Clear History
            </button>
          )}
        </div>

        {historyJobs.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-white/10 p-8 text-center text-xs text-zinc-500">
            No completed or failed conversions yet.
          </div>
        ) : (
          <div className="space-y-2">
            {historyJobs.map((job) => {
              const isDone = job.status === 'done'
              const isFailed = job.status === 'failed'
              const logsOpen = Boolean(expandedLogs[job.id])
              return (
                <div
                  key={job.id}
                  className={`bg-[#18181b] border rounded-xl p-3.5 space-y-2 ${
                    isFailed ? 'border-rose-500/30' : 'border-white/8'
                  }`}
                >
                  <div className="flex flex-col sm:flex-row sm:items-start gap-3">
                    <div className="flex items-start gap-3 min-w-0 flex-1">
                      {isDone ? (
                        <CheckCircle2 size={18} className="text-emerald-400 shrink-0 mt-0.5" />
                      ) : isFailed ? (
                        <AlertCircle size={18} className="text-rose-400 shrink-0 mt-0.5" />
                      ) : (
                        <X size={18} className="text-zinc-500 shrink-0 mt-0.5" />
                      )}

                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-semibold text-white break-words leading-snug">
                          {job.title || job.url}
                        </div>
                        <div className={`text-xs mt-0.5 break-words leading-relaxed ${isFailed ? 'text-rose-300' : 'text-zinc-400'}`}>
                          {job.message}
                        </div>
                        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-0.5 text-[11px] text-zinc-500 mt-1">
                          {job.artist && <span>{job.artist}</span>}
                          {job.finished_at > 0 && <span>{formatTimeAgo(job.finished_at)}</span>}
                          {job.started_at && job.finished_at ? (
                            <span>took {formatElapsed(job.started_at, job.finished_at)}</span>
                          ) : null}
                        </div>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 pl-7 sm:pl-0 sm:shrink-0">
                      {isDone && job.mac_only && (
                        <button
                          type="button"
                          disabled={syncingJobId !== null}
                          onClick={() => handleSendToPiano(job)}
                          className="px-3 py-1.5 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-zinc-950 font-bold text-xs"
                        >
                          {syncingJobId === job.id ? 'Sending...' : 'Send to Piano'}
                        </button>
                      )}
                      {isDone && job.midi_filename && (
                        <a
                          href={`/api/youtube/jobs/${job.id}/midi`}
                          className="px-2.5 py-1.5 rounded-full bg-white/10 hover:bg-white/15 text-zinc-100 font-semibold text-xs flex items-center gap-1"
                        >
                          <Download size={13} /> Download MIDI
                        </a>
                      )}
                      {isDone && job.song_uid && (
                        <>
                          <button
                            type="button"
                            onClick={() => onPlaySongUid(job.song_uid)}
                            className="px-3 py-1.5 rounded-full bg-emerald-500 hover:bg-emerald-400 text-zinc-950 font-bold text-xs flex items-center gap-1"
                          >
                            {job.song_uid === currentSongUid && isPlaying ? (
                              <>
                                <Pause size={12} className="fill-zinc-950" /> Pause
                              </>
                            ) : (
                              <>
                                <Play size={12} className="fill-zinc-950" /> Play
                              </>
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => onAddToQueueUid(job.song_uid)}
                            className="px-2.5 py-1.5 rounded-full bg-white/10 hover:bg-white/15 text-zinc-100 font-semibold text-xs flex items-center gap-1"
                          >
                            <ListPlus size={13} /> Queue
                          </button>
                        </>
                      )}
                      {isDone && !job.song_uid && !job.mac_only && (
                        <>
                          <button
                            type="button"
                            disabled={syncingJobId === job.id}
                            onClick={() => handleSyncAndPlay(job, true)}
                            className="px-3 py-1.5 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-zinc-950 font-bold text-xs flex items-center gap-1"
                          >
                            {syncingJobId === job.id ? (
                              <Loader2 size={12} className="animate-spin" />
                            ) : (
                              <Play size={12} className="fill-zinc-950" />
                            )}
                            <span>{syncingJobId === job.id ? 'Loading...' : 'Play'}</span>
                          </button>
                          <button
                            type="button"
                            disabled={syncingJobId === job.id}
                            onClick={() => handleSyncAndPlay(job, false)}
                            className="px-2.5 py-1.5 rounded-full bg-white/10 hover:bg-white/15 disabled:opacity-50 text-zinc-100 font-semibold text-xs flex items-center gap-1"
                          >
                            <ListPlus size={13} /> Queue
                          </button>
                        </>
                      )}
                      {(isFailed || job.status === 'cancelled') && job.can_retry !== false && (
                        <button
                          type="button"
                          onClick={() => handleRetry(job.id)}
                          className="px-3 py-1.5 rounded-full bg-white/10 hover:bg-white/15 text-white font-semibold text-xs flex items-center gap-1"
                        >
                          <RotateCcw size={12} /> Retry
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => toggleLogs(job.id)}
                        className="px-2.5 py-1.5 rounded-lg bg-white/6 hover:bg-white/12 text-[11px] font-semibold text-zinc-300 flex items-center gap-1"
                      >
                        <Terminal size={12} />
                        <span>{isFailed ? 'Inspect' : 'Logs'}</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => handleCancelOrDelete(job.id)}
                        title="Remove from history"
                        className="p-1.5 rounded-lg text-zinc-500 hover:text-rose-400 hover:bg-white/8"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  </div>

                  {logsOpen && (
                    <div className="space-y-2 pt-1.5 border-t border-white/8">
                      {job.error && (
                        <div className="rounded-lg bg-rose-500/12 border border-rose-500/30 p-2.5 text-xs text-rose-200 whitespace-pre-wrap break-words font-mono">
                          {job.error}
                        </div>
                      )}
                      <div className="flex items-center justify-between text-[11px] text-zinc-400">
                        <span className="truncate font-mono">{job.source_filename || job.url}</span>
                        <button
                          type="button"
                          onClick={() => copyJobLog(job)}
                          className="px-2 py-1 rounded bg-white/8 hover:bg-white/15 text-zinc-200 flex items-center gap-1 shrink-0"
                        >
                          {copiedId === job.id ? <Check size={11} className="text-emerald-400" /> : <Copy size={11} />}
                          <span>{copiedId === job.id ? 'Copied' : 'Copy Log'}</span>
                        </button>
                      </div>
                      {job.logs && job.logs.length > 0 && (
                        <pre className="max-h-56 overflow-y-auto rounded-xl bg-black/60 border border-white/10 p-3 text-[11px] leading-relaxed text-zinc-300 font-mono whitespace-pre-wrap break-words">
                          {job.logs.join('\n')}
                        </pre>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </section>

      {/* Abort / Remove Confirmation Modal */}
      {confirmAbortJob && (
        <div
          className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
          onClick={aborting ? undefined : () => setConfirmAbortJob(null)}
        >
          <div
            className="w-full max-w-md rounded-2xl bg-[#18181c] border border-white/12 shadow-2xl overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-5 py-4 border-b border-white/8 flex items-start gap-3">
              <div className="w-9 h-9 rounded-xl bg-rose-500/15 border border-rose-500/35 flex items-center justify-center shrink-0">
                <AlertCircle size={18} className="text-rose-400" />
              </div>
              <div className="min-w-0">
                <h3 className="text-base font-bold text-white">
                  {confirmAbortJob.isActive ? 'Abort Processing?' : 'Remove From Queue?'}
                </h3>
                <p className="text-xs text-zinc-400 mt-0.5 truncate">
                  {confirmAbortJob.job.title || confirmAbortJob.job.url}
                </p>
              </div>
            </div>

            <div className="p-5 text-xs text-zinc-300 leading-relaxed space-y-2">
              {confirmAbortJob.isActive ? (
                <>
                  <p>
                    This will <strong className="text-white">immediately stop</strong> the download/transcription, delete all temporary audio files from this Mac, and remove this song from the queue.
                  </p>
                  <p className="text-zinc-400">
                    Nothing will be uploaded to your piano, and the next song waiting in the queue (if any) will start automatically.
                  </p>
                </>
              ) : (
                <p>
                  This will remove this video from the waiting queue so it will not be downloaded or sent to your piano.
                </p>
              )}
            </div>

            <div className="px-5 py-3.5 border-t border-white/8 bg-black/20 flex items-center justify-end gap-2">
              <button
                type="button"
                disabled={aborting}
                onClick={() => setConfirmAbortJob(null)}
                className="px-4 py-2 rounded-full bg-white/8 hover:bg-white/14 text-xs font-semibold text-zinc-200"
              >
                {confirmAbortJob.isActive ? 'Keep Running' : 'Cancel'}
              </button>
              <button
                type="button"
                disabled={aborting}
                onClick={handleConfirmedAbort}
                className="px-4 py-2 rounded-full bg-rose-500 hover:bg-rose-400 disabled:opacity-50 text-white font-bold text-xs inline-flex items-center gap-1.5"
              >
                {aborting ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                <span>{confirmAbortJob.isActive ? 'Abort & Delete' : 'Remove'}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
