import React, { useEffect, useState } from 'react'
import { Download, Loader2, Sparkles, X, CheckCircle2, ExternalLink } from 'lucide-react'

export interface UpdateInfo {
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

interface UpdateModalProps {
  info: UpdateInfo
  onClose: () => void
  onUpdateChanged: (next: UpdateInfo) => void
  onNotify: (msg: string) => void
}

function parseReleaseNotes(raw?: string): string[] {
  if (!raw || !raw.trim()) {
    return ['Bug fixes and performance improvements for Disklavier Studio.']
  }
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith('#'))
    .map((l) => l.replace(/^[-*•]\s+/, '').replace(/\*\*(.+?)\*\*/g, '$1'))
  return lines.length > 0 ? lines : [raw.trim()]
}

export const UpdateModal: React.FC<UpdateModalProps> = ({
  info,
  onClose,
  onUpdateChanged,
  onNotify,
}) => {
  const [installing, setInstalling] = useState(Boolean(info.applying))
  const [restarting, setRestarting] = useState(false)
  const [errMsg, setErrMsg] = useState(info.error || '')

  // Poll until the updated server comes back online, then reload the UI automatically
  useEffect(() => {
    if (!restarting) return
    let cancelled = false
    const timer = window.setInterval(async () => {
      try {
        const res = await fetch('/api/status', { cache: 'no-store' })
        if (res.ok && !cancelled) {
          const data = await res.json()
          const ver = data?.app?.version || ''
          if (!info.latest_tag || ver === info.latest_tag || ver !== info.current_version) {
            window.location.reload()
          }
        }
      } catch {
        // Server is restarting; keep polling
      }
    }, 1500)
    const fallback = window.setTimeout(() => {
      if (!cancelled) window.location.reload()
    }, 18000)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      window.clearTimeout(fallback)
    }
  }, [restarting, info.latest_tag, info.current_version])

  const handleInstall = async () => {
    setInstalling(true)
    setErrMsg('')
    try {
      const res = await fetch('/api/update/apply', { method: 'POST' })
      const data: UpdateInfo = await res.json()
      onUpdateChanged(data)
      if (data.error) {
        setErrMsg(data.error)
        setInstalling(false)
      } else {
        setRestarting(true)
        onNotify('Installing update and restarting Disklavier Studio...')
      }
    } catch {
      setErrMsg('Could not start update. Please try again.')
      setInstalling(false)
    }
  }

  const bullets = parseReleaseNotes(info.release_notes)

  return (
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4"
      onClick={restarting ? undefined : onClose}
    >
      <div
        className="w-full max-w-lg rounded-2xl bg-[#161922] border border-white/12 shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="px-5 py-4 border-b border-white/8 flex items-start justify-between gap-3 bg-gradient-to-r from-emerald-500/12 to-transparent">
          <div className="flex items-start gap-3">
            <div className="w-10 h-10 rounded-xl bg-emerald-500/20 border border-emerald-400/35 flex items-center justify-center shrink-0">
              <Sparkles size={18} className="text-emerald-400" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white">
                {info.release_name || `Disklavier Studio ${info.latest_tag || 'Update'}`}
              </h2>
              <div className="flex items-center gap-2 text-xs text-zinc-400 mt-0.5">
                <span className="font-mono px-1.5 py-0.5 rounded bg-white/8 text-zinc-300">
                  {info.current_version}
                </span>
                <span>&rarr;</span>
                <span className="font-mono px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-semibold">
                  {info.latest_tag || 'latest'}
                </span>
              </div>
            </div>
          </div>
          {!restarting && (
            <button
              type="button"
              onClick={onClose}
              className="p-1.5 rounded-lg text-zinc-400 hover:text-white hover:bg-white/10"
            >
              <X size={16} />
            </button>
          )}
        </div>

        {/* Body: What's New */}
        <div className="p-5 space-y-4">
          <div className="space-y-2">
            <div className="text-[11px] font-bold uppercase tracking-wider text-emerald-400">
              What&apos;s New
            </div>
            <ul className="space-y-2 max-h-60 overflow-y-auto pr-1">
              {bullets.map((item, idx) => (
                <li key={idx} className="flex items-start gap-2 text-sm text-zinc-200 leading-relaxed">
                  <CheckCircle2 size={15} className="text-emerald-400 shrink-0 mt-1" />
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          </div>

          <div className="text-xs text-zinc-400 bg-white/[0.04] border border-white/8 rounded-xl px-3.5 py-2.5">
            All of your playlists, liked songs, YouTube history, and piano library stay completely intact.
          </div>

          {errMsg && (
            <div className="text-xs text-rose-200 bg-rose-500/15 border border-rose-500/35 rounded-xl px-3.5 py-2.5">
              {errMsg}
            </div>
          )}

          {restarting && (
            <div className="flex items-center gap-2.5 text-xs text-emerald-300 bg-emerald-500/12 border border-emerald-500/30 rounded-xl px-3.5 py-2.5">
              <Loader2 size={14} className="animate-spin shrink-0" />
              <span>Installing update and restarting Disklavier Studio... This page will refresh automatically.</span>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="px-5 py-3.5 border-t border-white/8 bg-black/20 flex flex-wrap items-center justify-between gap-2">
          <a
            href={info.release_url}
            target="_blank"
            rel="noreferrer"
            className="text-xs text-zinc-400 hover:text-zinc-200 inline-flex items-center gap-1"
          >
            <span>View on GitHub</span>
            <ExternalLink size={12} />
          </a>

          <div className="flex items-center gap-2">
            {!restarting && (
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 rounded-full bg-white/8 hover:bg-white/14 text-xs font-semibold text-zinc-200"
              >
                Later
              </button>
            )}
            {!info.is_dev_checkout && (
              <button
                type="button"
                disabled={installing || restarting}
                onClick={handleInstall}
                className="px-5 py-2 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-zinc-950 font-bold text-xs inline-flex items-center gap-1.5"
              >
                {installing || restarting ? (
                  <Loader2 size={14} className="animate-spin" />
                ) : (
                  <Download size={14} />
                )}
                <span>{restarting ? 'Restarting...' : installing ? 'Downloading...' : 'Update & Restart Now'}</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
