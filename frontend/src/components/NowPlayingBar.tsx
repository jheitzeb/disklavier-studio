import React, { useEffect, useRef, useState } from 'react'
import {
  Play,
  Pause,
  Square,
  SkipBack,
  SkipForward,
  Shuffle,
  Repeat,
  Repeat1,
  Volume2,
  VolumeX,
  SlidersHorizontal,
  ListMusic,
  Heart,
  ChevronDown,
  Headphones,
  Music,
  Plus,
  Minus,
  Loader2,
  MoreHorizontal,
} from 'lucide-react'
import type { PianoState, QueueState, Song } from '../types'
import { api, formatDuration } from '../api'
import { Artwork, GENRE_COLORS } from './Artwork'

// Perceptual curve for Mark IV acoustic mode so the quiet evening range (0..20)
// gets ~35% of the slider travel instead of being crammed into the first few pixels.
const ACOUSTIC_GAMMA = 1.75
function sliderToHw(pct: number, isAcoustic: boolean): number {
  const clamped = Math.max(0, Math.min(100, pct))
  if (!isAcoustic) return Math.round((clamped / 100) * 127)
  return Math.round(127 * Math.pow(clamped / 100, ACOUSTIC_GAMMA))
}
function hwToSlider(hw: number, isAcoustic: boolean): number {
  const clamped = Math.max(0, Math.min(127, hw))
  if (!isAcoustic) return Math.round((clamped / 127) * 100)
  return Math.round(100 * Math.pow(clamped / 127, 1 / ACOUSTIC_GAMMA))
}

interface NowPlayingBarProps {
  state: PianoState
  queue: QueueState
  loading?: boolean
  optimisticSong?: Song | null
  onNext?: () => void
  onPrev?: () => void
  onOpenControls: () => void
  onOpenQueue: () => void
  onToggleFavorite: (song: Song) => void
  onAddToPlaylist: (song: Song) => void
  onMoreSong?: (song: Song) => void
  onOpenArtist: (artist: string) => void
  onOpenAlbum: (source: string, albumId: number) => void
  onNotify?: (msg: string) => void
}

export const NowPlayingBar: React.FC<NowPlayingBarProps> = ({
  state,
  queue,
  loading = false,
  optimisticSong = null,
  onNext,
  onPrev,
  onOpenControls,
  onOpenQueue,
  onToggleFavorite,
  onAddToPlaylist,
  onMoreSong,
  onOpenArtist,
  onOpenAlbum,
  onNotify,
}) => {
  const [expanded, setExpanded] = useState(false)
  const [localTime, setLocalTime] = useState(state.time_ms)
  const [scrubbing, setScrubbing] = useState(false)
  const [localVol, setLocalVol] = useState(
    state.quiet_mode === 'quiet' ? state.volumes.main_quiet : state.volumes.main_acoustic
  )
  const [heartPop, setHeartPop] = useState(false)
  // Mobile mini-player swipe-to-skip & swipe-up-to-expand state
  const [miniDx, setMiniDx] = useState(0)
  const [miniExiting, setMiniExiting] = useState<'left' | 'right' | null>(null)
  const [trackEnterDir, setTrackEnterDir] = useState<'left' | 'right' | null>(null)
  // Expanded sheet drag-to-dismiss & album-art swipe-to-skip state
  const [sheetDy, setSheetDy] = useState(0)
  const [artDx, setArtDx] = useState(0)
  const [artExiting, setArtExiting] = useState<'left' | 'right' | null>(null)

  const miniTouch = useRef<{ x: number; y: number; t: number; axis: 'x' | 'y' | null; swiped: boolean }>({
    x: 0,
    y: 0,
    t: 0,
    axis: null,
    swiped: false,
  })
  const sheetTouch = useRef<{ x: number; y: number; axis: 'x' | 'y' | null }>({ x: 0, y: 0, axis: null })
  const artTouch = useRef<{ x: number; y: number; t: number; axis: 'x' | 'y' | null }>({
    x: 0,
    y: 0,
    t: 0,
    axis: null,
  })
  const volTimer = useRef<number | null>(null)
  const volGuardUntil = useRef<number>(0)
  const seekGuardUntil = useRef<number>(0)

  const triggerNext = () => {
    if (onNext) onNext()
    else api.next()
  }
  const triggerPrev = () => {
    if (onPrev) onPrev()
    else api.prev()
  }

  const handleLikeClick = (song: Song) => {
    if (typeof navigator !== 'undefined' && 'vibrate' in navigator) {
      try { navigator.vibrate(10) } catch { /* ignore */ }
    }
    setHeartPop(true)
    window.setTimeout(() => setHeartPop(false), 340)
    onToggleFavorite(song)
  }

  useEffect(() => {
    if (!expanded) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setExpanded(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [expanded])

  const triggerTrackEnter = (dir: 'left' | 'right') => {
    setTrackEnterDir(dir)
    window.setTimeout(() => setTrackEnterDir(null), 300)
  }

  // Mini bar touch handlers (Spotify mobile horizontal swipe to skip + swipe up to expand)
  const onMiniTouchStart = (e: React.TouchEvent) => {
    if (e.touches.length !== 1) return
    const t = e.touches[0]
    miniTouch.current = { x: t.clientX, y: t.clientY, t: Date.now(), axis: null, swiped: false }
  }
  const onMiniTouchMove = (e: React.TouchEvent) => {
    if (e.touches.length !== 1) return
    const t = e.touches[0]
    const dx = t.clientX - miniTouch.current.x
    const dy = t.clientY - miniTouch.current.y
    if (!miniTouch.current.axis) {
      if (Math.abs(dx) > 9 && Math.abs(dx) > Math.abs(dy) * 1.2) {
        miniTouch.current.axis = 'x'
        miniTouch.current.swiped = true
      } else if (Math.abs(dy) > 12 && Math.abs(dy) > Math.abs(dx) * 1.2) {
        miniTouch.current.axis = 'y'
        if (dy < -16) miniTouch.current.swiped = true
      }
    }
    if (miniTouch.current.axis === 'x') {
      setMiniDx(Math.max(-150, Math.min(150, dx * 0.92)))
    }
  }
  const onMiniTouchEnd = (e: React.TouchEvent) => {
    const endTouch = e.changedTouches[0]
    const dx = endTouch ? endTouch.clientX - miniTouch.current.x : miniDx
    const dy = endTouch ? endTouch.clientY - miniTouch.current.y : 0
    const elapsed = Math.max(1, Date.now() - miniTouch.current.t)
    const velocity = Math.abs(dx) / elapsed

    if (miniTouch.current.axis === 'y' && dy < -34) {
      setExpanded(true)
      setMiniDx(0)
      return
    }

    if (miniTouch.current.axis === 'x') {
      const goNext = miniDx < -52 || (dx < -28 && velocity > 0.35)
      const goPrev = miniDx > 52 || (dx > 28 && velocity > 0.35)
      if (goNext) {
        try { navigator.vibrate?.(12) } catch { /* ignore */ }
        setMiniExiting('left')
        window.setTimeout(() => {
          triggerNext()
          setMiniExiting(null)
          setMiniDx(0)
          triggerTrackEnter('right')
        }, 165)
        return
      }
      if (goPrev) {
        try { navigator.vibrate?.(12) } catch { /* ignore */ }
        setMiniExiting('right')
        window.setTimeout(() => {
          triggerPrev()
          setMiniExiting(null)
          setMiniDx(0)
          triggerTrackEnter('left')
        }, 165)
        return
      }
    }
    setMiniDx(0)
  }

  // Expanded sheet drag-down-to-dismiss
  const onSheetTouchStart = (e: React.TouchEvent) => {
    if (e.touches.length !== 1) return
    const target = e.target as HTMLElement
    if (target.closest('input[type="range"]')) return
    sheetTouch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY, axis: null }
  }
  const onSheetTouchMove = (e: React.TouchEvent) => {
    if (e.touches.length !== 1 || !sheetTouch.current.y) return
    const dx = e.touches[0].clientX - sheetTouch.current.x
    const dy = e.touches[0].clientY - sheetTouch.current.y
    if (!sheetTouch.current.axis) {
      if (dy > 14 && dy > Math.abs(dx) * 1.4) {
        sheetTouch.current.axis = 'y'
      } else if (Math.abs(dx) > 14) {
        sheetTouch.current.axis = 'x'
      }
    }
    if (sheetTouch.current.axis === 'y' && dy > 0) {
      setSheetDy(Math.min(280, dy * 0.85))
    }
  }
  const onSheetTouchEnd = () => {
    if (sheetDy > 88) {
      setExpanded(false)
    }
    setSheetDy(0)
    sheetTouch.current = { x: 0, y: 0, axis: null }
  }

  // Expanded album artwork swipe left/right to skip
  const onArtTouchStart = (e: React.TouchEvent) => {
    if (e.touches.length !== 1) return
    artTouch.current = { x: e.touches[0].clientX, y: e.touches[0].clientY, t: Date.now(), axis: null }
  }
  const onArtTouchMove = (e: React.TouchEvent) => {
    if (e.touches.length !== 1) return
    const dx = e.touches[0].clientX - artTouch.current.x
    const dy = e.touches[0].clientY - artTouch.current.y
    if (!artTouch.current.axis && Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) * 1.2) {
      artTouch.current.axis = 'x'
    }
    if (artTouch.current.axis === 'x') {
      e.stopPropagation()
      setArtDx(Math.max(-180, Math.min(180, dx * 0.9)))
    }
  }
  const onArtTouchEnd = (e: React.TouchEvent) => {
    if (artTouch.current.axis !== 'x') {
      setArtDx(0)
      return
    }
    e.stopPropagation()
    const endX = e.changedTouches[0]?.clientX ?? artTouch.current.x
    const dx = endX - artTouch.current.x
    const velocity = Math.abs(dx) / Math.max(1, Date.now() - artTouch.current.t)
    if (artDx < -58 || (dx < -30 && velocity > 0.35)) {
      try { navigator.vibrate?.(12) } catch { /* ignore */ }
      setArtExiting('left')
      window.setTimeout(() => {
        triggerNext()
        setArtExiting(null)
        setArtDx(0)
        triggerTrackEnter('right')
      }, 170)
    } else if (artDx > 58 || (dx > 30 && velocity > 0.35)) {
      try { navigator.vibrate?.(12) } catch { /* ignore */ }
      setArtExiting('right')
      window.setTimeout(() => {
        triggerPrev()
        setArtExiting(null)
        setArtDx(0)
        triggerTrackEnter('left')
      }, 170)
    } else {
      setArtDx(0)
    }
  }

  const isPlaying = !optimisticSong && state.playback_status === 'play'
  const isLoading =
    loading ||
    Boolean(optimisticSong) ||
    state.playback_status === 'load' ||
    state.playback_status === 'loading' ||
    state.playback_status === 'loaded'
  const currentSong = optimisticSong || state.current_song || queue.current
  const duration = currentSong?.duration_ms || 0

  useEffect(() => {
    if (optimisticSong) {
      setLocalTime(0)
      return
    }
    if (!scrubbing && Date.now() > seekGuardUntil.current) {
      setLocalTime(state.time_ms)
    }
  }, [state.time_ms, scrubbing, optimisticSong])

  useEffect(() => {
    if (!isPlaying || scrubbing) return
    const id = window.setInterval(() => {
      setLocalTime((prev) => (duration > 0 ? Math.min(duration, prev + 250) : prev + 250))
    }, 250)
    return () => window.clearInterval(id)
  }, [isPlaying, scrubbing, duration])

  const isAcoustic = state.quiet_mode !== 'quiet'
  const activeVolKind = isAcoustic ? 'main_acoustic' : 'main_quiet'
  const remoteVol = state.volumes[activeVolKind]
  useEffect(() => {
    if (Date.now() > volGuardUntil.current) {
      setLocalVol(remoteVol)
    }
  }, [remoteVol, activeVolKind])

  const commitHardwareVolume = (hwVal: number) => {
    const clamped = Math.max(0, Math.min(127, Math.round(hwVal)))
    setLocalVol(clamped)
    volGuardUntil.current = Date.now() + 900
    if (volTimer.current) window.clearTimeout(volTimer.current)
    volTimer.current = window.setTimeout(() => {
      api.setVolume(activeVolKind, clamped)
    }, 60)
  }

  const handleSliderChange = (pct: number) => {
    commitHardwareVolume(sliderToHw(pct, isAcoustic))
  }

  const stepVolume = (dir: -1 | 1) => {
    const step = isAcoustic && localVol <= 20 ? 1 : 4
    commitHardwareVolume(localVol + dir * step)
  }

  const sliderPct = hwToSlider(localVol, isAcoustic)

  const handleSeekCommit = async (val: number) => {
    setScrubbing(false)
    setLocalTime(val)
    seekGuardUntil.current = Date.now() + 1800
    try {
      await api.seek(val)
    } catch (err: any) {
      onNotify?.(err?.message || 'Could not seek on piano')
    }
  }

  const cycleRepeat = () => {
    const next = queue.repeat_mode === 'off' ? 'all' : queue.repeat_mode === 'all' ? 'one' : 'off'
    api.setRepeat(next)
  }

  const togglePlayPause = async () => {
    try {
      if (isPlaying) await api.pause()
      else await api.play()
    } catch (err: any) {
      onNotify?.(err?.message || 'Could not reach piano')
    }
  }

  const progressPct = duration > 0 ? Math.min(100, (localTime / duration) * 100) : 0
  const accentColors = GENRE_COLORS[currentSong?.primary_genre || 'piano_solo'] || ['#2c3a4f', '#18202c']
  const activeQueueIdx =
    currentSong && queue.items.length > 0
      ? queue.items.findIndex((i) => i.queue_id === currentSong.queue_id || i.uid === currentSong.uid)
      : queue.current_index
  const nextQueuedTitle =
    activeQueueIdx >= 0 && activeQueueIdx + 1 < queue.items.length
      ? queue.items[activeQueueIdx + 1].title
      : queue.up_next[0]?.title || ''

  return (
    <>
      {/* Full-screen Expanded Now Playing Sheet */}
      {expanded && (
        <div
          onTouchStart={onSheetTouchStart}
          onTouchMove={onSheetTouchMove}
          onTouchEnd={onSheetTouchEnd}
          className="fixed inset-0 z-50 bg-[#121212] flex flex-col px-5 pt-2.5 pb-safe overflow-y-auto animate-sheet-up transition-[background] duration-500"
          style={{
            backgroundImage: `linear-gradient(180deg, ${accentColors[0]}cc 0%, #14171f 46%, #0b0b0d 100%)`,
            transform: sheetDy > 0 ? `translateY(${sheetDy}px)` : undefined,
            transition: sheetDy > 0 ? 'none' : 'transform 0.24s cubic-bezier(0.22, 1, 0.36, 1)',
            opacity: sheetDy > 0 ? Math.max(0.55, 1 - sheetDy / 360) : 1,
          }}
        >
          {/* Native iOS drag handle */}
          <div className="flex justify-center pb-2">
            <div className="w-10 h-1 rounded-full bg-white/25" />
          </div>

          <div className="flex items-center justify-between mb-3">
            <button
              type="button"
              onClick={() => setExpanded(false)}
              className="p-2 -ml-2 rounded-full text-zinc-200 hover:bg-white/10 active:scale-90 transition-transform"
            >
              <ChevronDown size={24} />
            </button>
            <div className="text-center min-w-0 px-2">
              <div className="text-[10px] uppercase tracking-widest text-white/60 font-semibold">
                {state.friendly_name}
              </div>
              <div className="text-xs text-white font-semibold truncate max-w-[210px]">
                {queue.context_name || currentSong?.album_title || 'Now Playing'}
              </div>
            </div>
            <button
              type="button"
              onClick={() => {
                setExpanded(false)
                onOpenControls()
              }}
              className="p-2 -mr-2 rounded-full text-zinc-200 hover:bg-white/10 active:scale-90 transition-transform"
              title="Sound & Piano Controls"
            >
              <SlidersHorizontal size={19} />
            </button>
          </div>

          <div className="flex-1 flex flex-col items-center justify-center max-w-sm mx-auto w-full gap-4">
            <div
              onTouchStart={onArtTouchStart}
              onTouchMove={onArtTouchMove}
              onTouchEnd={onArtTouchEnd}
              className={`touch-pan-y select-none ${
                trackEnterDir === 'right'
                  ? 'animate-track-in-right'
                  : trackEnterDir === 'left'
                  ? 'animate-track-in-left'
                  : ''
              }`}
              style={{
                transform: artExiting
                  ? `translateX(${artExiting === 'left' ? '-115%' : '115%'}) rotate(${artExiting === 'left' ? '-6deg' : '6deg'})`
                  : artDx !== 0
                  ? `translateX(${artDx}px) rotate(${artDx * 0.03}deg)`
                  : undefined,
                opacity: artExiting ? 0 : artDx !== 0 ? Math.max(0.45, 1 - Math.abs(artDx) / 260) : 1,
                transition: artDx !== 0 && !artExiting ? 'none' : 'transform 0.2s ease-out, opacity 0.2s ease-out',
              }}
            >
              <Artwork
                seed={currentSong?.album_title || currentSong?.title || 'Disklavier'}
                src={currentSong?.artwork_url}
                resolve={
                  currentSong
                    ? {
                        title: currentSong.title,
                        artist: currentSong.artist,
                        album: currentSong.album_title,
                        song_uid: currentSong.uid,
                      }
                    : undefined
                }
                genre={currentSong?.primary_genre}
                size="xl"
                rounded="xl"
                className="shadow-2xl"
              />
            </div>

            <div className="w-full flex items-center justify-between gap-2 pt-1">
              <div className="min-w-0 flex-1">
                <h2 className="text-xl font-bold text-white truncate">
                  {currentSong?.title || (isLoading ? 'Loading song...' : 'Ready to Play')}
                </h2>
                <button
                  type="button"
                  onClick={() => {
                    if (currentSong?.artist) {
                      setExpanded(false)
                      onOpenArtist(currentSong.artist)
                    }
                  }}
                  className="text-sm text-zinc-300 hover:text-white truncate block"
                >
                  {isLoading ? 'Loading on piano...' : currentSong?.artist || currentSong?.album_title || 'Pick any song to play'}
                </button>
              </div>
              {currentSong && (
                <div className="flex items-center shrink-0">
                  <button
                    type="button"
                    onClick={() => handleLikeClick(currentSong)}
                    className={`p-2 rounded-full ${
                      currentSong.is_favorite ? 'text-emerald-400' : 'text-zinc-300 hover:text-white'
                    }`}
                  >
                    <Heart
                      size={20}
                      className={`${currentSong.is_favorite ? 'fill-emerald-400' : ''} ${heartPop ? 'animate-heart-pop' : ''}`}
                    />
                  </button>
                  <button
                    type="button"
                    onClick={() => onAddToPlaylist(currentSong)}
                    title="Add to playlist"
                    className="p-2 rounded-full text-zinc-300 hover:text-white"
                  >
                    <Plus size={20} />
                  </button>
                  {onMoreSong && (
                    <button
                      type="button"
                      onClick={() => onMoreSong(currentSong)}
                      title="Song options & delete"
                      aria-label="Song options"
                      className="p-2 rounded-full text-zinc-300 hover:text-white"
                    >
                      <MoreHorizontal size={20} />
                    </button>
                  )}
                </div>
              )}
            </div>

            {/* Scrubber */}
            <div className="w-full">
              <input
                type="range"
                min={0}
                max={Math.max(duration, 1000)}
                value={Math.min(localTime, Math.max(duration, 1000))}
                disabled={duration <= 0}
                onChange={(e) => {
                  setScrubbing(true)
                  setLocalTime(Number(e.target.value))
                }}
                onPointerUp={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
                onTouchEnd={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
                onKeyUp={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
                className="w-full piano-slider"
              />
              <div className="flex justify-between text-[11px] text-zinc-400 tabular-nums mt-1">
                <span>{formatDuration(localTime)}</span>
                <span>{formatDuration(duration)}</span>
              </div>
            </div>

            {/* Transport controls */}
            <div className="w-full flex items-center justify-between px-1">
              <button
                type="button"
                onClick={() => api.setShuffle(!queue.shuffle)}
                className={`p-2 rounded-full ${queue.shuffle ? 'text-emerald-400' : 'text-zinc-400'}`}
              >
                <Shuffle size={19} />
              </button>
              <button
                type="button"
                onClick={triggerPrev}
                className="p-2.5 rounded-full text-white hover:bg-white/10 active:scale-90 transition-transform"
              >
                <SkipBack size={26} className="fill-white" />
              </button>
              <button
                type="button"
                onClick={togglePlayPause}
                className="w-14 h-14 rounded-full bg-white text-zinc-950 flex items-center justify-center shadow-lg active:scale-95 transition-transform"
              >
                {isLoading ? (
                  <Loader2 size={26} className="animate-spin text-zinc-950" />
                ) : isPlaying ? (
                  <Pause size={26} className="fill-zinc-950" />
                ) : (
                  <Play size={26} className="fill-zinc-950 ml-0.5" />
                )}
              </button>
              <button
                type="button"
                onClick={triggerNext}
                className="p-2.5 rounded-full text-white hover:bg-white/10 active:scale-90 transition-transform"
              >
                <SkipForward size={26} className="fill-white" />
              </button>
              <button
                type="button"
                onClick={cycleRepeat}
                className={`p-2 rounded-full ${
                  queue.repeat_mode !== 'off' ? 'text-emerald-400' : 'text-zinc-400'
                }`}
              >
                {queue.repeat_mode === 'one' ? <Repeat1 size={19} /> : <Repeat size={19} />}
              </button>
            </div>

            {/* Compact Volume + Acoustic/Quiet card */}
            <div className="w-full bg-white/[0.06] rounded-xl p-3 space-y-2.5 border border-white/8">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => stepVolume(-1)}
                  title="Quieter (fine step)"
                  className="w-7 h-7 rounded-full bg-white/10 hover:bg-white/18 text-zinc-200 flex items-center justify-center shrink-0"
                >
                  <Minus size={14} />
                </button>
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={sliderPct}
                  onChange={(e) => handleSliderChange(Number(e.target.value))}
                  className="flex-1 piano-slider"
                />
                <button
                  type="button"
                  onClick={() => stepVolume(1)}
                  title="Louder (fine step)"
                  className="w-7 h-7 rounded-full bg-white/10 hover:bg-white/18 text-zinc-200 flex items-center justify-center shrink-0"
                >
                  <Plus size={14} />
                </button>
                <span className="text-[11px] font-semibold tabular-nums text-zinc-300 min-w-[44px] text-right">
                  {isAcoustic && localVol === 0 ? 'Softest' : `${localVol}/127`}
                </span>
              </div>

              <div className="flex items-center justify-between">
                <div className="inline-flex rounded-lg bg-black/40 p-0.5 border border-white/8">
                  <button
                    type="button"
                    onClick={() => api.setQuietMode('acoustic')}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold flex items-center gap-1 ${
                      state.quiet_mode === 'acoustic'
                        ? 'bg-emerald-500 text-zinc-950'
                        : 'text-zinc-400'
                    }`}
                  >
                    <Music size={12} /> Acoustic
                  </button>
                  <button
                    type="button"
                    onClick={() => api.setQuietMode('quiet')}
                    className={`px-2.5 py-1 rounded-md text-[11px] font-semibold flex items-center gap-1 ${
                      state.quiet_mode === 'quiet'
                        ? 'bg-indigo-500 text-white'
                        : 'text-zinc-400'
                    }`}
                  >
                    <Headphones size={12} /> Quiet
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => api.stop()}
                    className="px-2.5 py-1 rounded-lg bg-white/10 text-[11px] font-medium text-zinc-200 flex items-center gap-1"
                  >
                    <Square size={10} className="fill-current" /> Stop
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setExpanded(false)
                      onOpenQueue()
                    }}
                    className="px-2.5 py-1 rounded-lg bg-white/10 text-[11px] font-medium text-zinc-200 flex items-center gap-1"
                  >
                    <ListMusic size={13} /> Queue ({queue.up_next.length})
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Tight Spotify-style Mobile Mini Player (swipe left/right to skip, swipe up or tap to expand) */}
      <div className="md:hidden fixed bottom-[54px] inset-x-2 z-40">
        <div
          onTouchStart={onMiniTouchStart}
          onTouchMove={onMiniTouchMove}
          onTouchEnd={onMiniTouchEnd}
          onClick={() => {
            if (miniTouch.current.swiped) {
              miniTouch.current.swiped = false
              return
            }
            setExpanded(true)
          }}
          className="relative backdrop-blur-xl border border-white/12 rounded-xl shadow-2xl overflow-hidden select-none touch-pan-y transition-[background] duration-500"
          style={{
            background: `linear-gradient(115deg, ${accentColors[0]}d9 0%, #1c2029f2 62%, #181a20f7 100%)`,
          }}
        >
          {/* Directional swipe peek hints (like Spotify mobile) */}
          {miniDx < -18 && (
            <div
              className="pointer-events-none absolute inset-y-0 right-16 flex items-center gap-1.5 text-[11px] font-semibold text-emerald-300 pr-2"
              style={{ opacity: Math.min(1, (Math.abs(miniDx) - 18) / 40) }}
            >
              <span className="truncate max-w-[110px]">{nextQueuedTitle || 'Next track'}</span>
              <SkipForward size={14} className="fill-emerald-300 shrink-0" />
            </div>
          )}
          {miniDx > 18 && (
            <div
              className="pointer-events-none absolute inset-y-0 left-3 flex items-center gap-1.5 text-[11px] font-semibold text-emerald-300"
              style={{ opacity: Math.min(1, (miniDx - 18) / 40) }}
            >
              <SkipBack size={14} className="fill-emerald-300 shrink-0" />
              <span>Previous</span>
            </div>
          )}

          <div className="flex items-center gap-2.5 px-2.5 py-2">
            {/* Sliding track info area (moves smoothly with finger on horizontal swipe) */}
            <div
              className={`flex items-center gap-2.5 min-w-0 flex-1 ${
                trackEnterDir === 'right'
                  ? 'animate-track-in-right'
                  : trackEnterDir === 'left'
                  ? 'animate-track-in-left'
                  : ''
              }`}
              style={{
                transform: miniExiting
                  ? `translateX(${miniExiting === 'left' ? '-115%' : '115%'})`
                  : miniDx !== 0
                  ? `translateX(${miniDx}px)`
                  : undefined,
                opacity: miniExiting ? 0 : miniDx !== 0 ? Math.max(0.32, 1 - Math.abs(miniDx) / 145) : 1,
                transition: miniDx !== 0 && !miniExiting ? 'none' : 'transform 0.18s cubic-bezier(0.22, 1, 0.36, 1), opacity 0.18s ease',
              }}
            >
              <div className="relative shrink-0">
                <Artwork
                  seed={currentSong?.album_title || currentSong?.title || 'Disklavier'}
                  src={currentSong?.artwork_url}
                  resolve={
                    currentSong
                      ? {
                          title: currentSong.title,
                          artist: currentSong.artist,
                          album: currentSong.album_title,
                          song_uid: currentSong.uid,
                        }
                      : undefined
                  }
                  genre={currentSong?.primary_genre}
                  size="xs"
                  rounded="sm"
                />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13px] font-semibold text-white truncate leading-tight">
                  {currentSong?.title || (isLoading ? 'Loading...' : state.connected ? 'Piano Ready' : 'Connecting...')}
                </div>
                <div className="text-[11px] text-white/70 truncate leading-tight mt-0.5 flex items-center gap-1">
                  {isLoading ? (
                    <span className="text-emerald-300 font-medium">Loading on piano...</span>
                  ) : (
                    <span className="truncate">{currentSong?.artist || currentSong?.album_title || state.friendly_name}</span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
              {currentSong && (
                <button
                  type="button"
                  onClick={() => handleLikeClick(currentSong)}
                  aria-label="Like song"
                  className={`p-2 rounded-full active:scale-90 transition-transform ${
                    currentSong.is_favorite ? 'text-emerald-400' : 'text-white/80'
                  }`}
                >
                  <Heart
                    size={18}
                    className={`${currentSong.is_favorite ? 'fill-emerald-400' : ''} ${heartPop ? 'animate-heart-pop' : ''}`}
                  />
                </button>
              )}
              <button
                type="button"
                onClick={togglePlayPause}
                aria-label={isPlaying ? 'Pause' : 'Play'}
                className="p-2 rounded-full text-white active:scale-90 transition-transform"
              >
                {isLoading ? (
                  <Loader2 size={21} className="animate-spin text-emerald-300" />
                ) : isPlaying ? (
                  <Pause size={21} className="fill-white" />
                ) : (
                  <Play size={21} className="fill-white" />
                )}
              </button>
            </div>
          </div>

          {/* Crisp progress hairline (falls back to subtle emerald live shimmer when playing a track without duration) */}
          <div className="h-[2.5px] bg-white/15 w-full overflow-hidden relative">
            {duration > 0 ? (
              <div
                className="h-full bg-white/95 transition-all duration-300 rounded-r-full"
                style={{ width: `${progressPct}%` }}
              />
            ) : isPlaying ? (
              <div className="h-full w-2/5 bg-gradient-to-r from-transparent via-emerald-400/90 to-transparent animate-live-shimmer" />
            ) : null}
          </div>
        </div>
      </div>

      {/* Desktop Spotify Bottom Bar */}
      <footer className="hidden md:grid grid-cols-[minmax(220px,1fr)_minmax(340px,1.5fr)_minmax(220px,1fr)] items-center gap-4 px-4 h-[76px] bg-[#0a0a0c] border-t border-white/10 shrink-0 z-30">
        <div className="flex items-center gap-3 min-w-0">
          <button type="button" onClick={() => setExpanded(true)} className="shrink-0">
            <Artwork
              seed={currentSong?.album_title || currentSong?.title || 'Disklavier'}
              src={currentSong?.artwork_url}
              resolve={
                currentSong
                  ? {
                      title: currentSong.title,
                      artist: currentSong.artist,
                      album: currentSong.album_title,
                      song_uid: currentSong.uid,
                    }
                  : undefined
              }
              genre={currentSong?.primary_genre}
              size="md"
              rounded="md"
            />
          </button>
          <div className="min-w-0 flex-1">
            <div className="text-[13px] font-semibold text-white truncate">
              {currentSong?.title || (isLoading ? 'Loading song...' : 'Ready to Play')}
            </div>
            <div className="text-[11px] text-zinc-400 truncate mt-0.5">
              {isLoading ? (
                <span className="text-emerald-400 font-medium">Loading on piano...</span>
              ) : currentSong?.artist ? (
                <button
                  type="button"
                  onClick={() => onOpenArtist(currentSong.artist)}
                  className="hover:text-white hover:underline truncate"
                >
                  {currentSong.artist}
                </button>
              ) : currentSong?.album_title ? (
                <button
                  type="button"
                  onClick={() => onOpenAlbum(currentSong.source, currentSong.album_id)}
                  className="hover:text-white hover:underline truncate"
                >
                  {currentSong.album_title}
                </button>
              ) : (
                <span>{state.friendly_name}</span>
              )}
            </div>
          </div>
          {currentSong && (
            <div className="flex items-center gap-0.5 shrink-0">
              <button
                type="button"
                onClick={() => handleLikeClick(currentSong)}
                title="Like song"
                className={`p-1.5 rounded-full active:scale-90 transition-transform ${
                  currentSong.is_favorite ? 'text-emerald-400' : 'text-zinc-400 hover:text-white'
                }`}
              >
                <Heart
                  size={15}
                  className={`${currentSong.is_favorite ? 'fill-emerald-400' : ''} ${heartPop ? 'animate-heart-pop' : ''}`}
                />
              </button>
              {onMoreSong && (
                <button
                  type="button"
                  onClick={() => onMoreSong(currentSong)}
                  title="Song options & delete"
                  className="p-1.5 rounded-full text-zinc-400 hover:text-white"
                >
                  <MoreHorizontal size={15} />
                </button>
              )}
            </div>
          )}
        </div>

        <div className="flex flex-col items-center justify-center max-w-lg w-full mx-auto">
          <div className="flex items-center gap-4 mb-1">
            <button
              type="button"
              onClick={() => api.setShuffle(!queue.shuffle)}
              className={`p-1 ${queue.shuffle ? 'text-emerald-400' : 'text-zinc-400 hover:text-white'}`}
            >
              <Shuffle size={15} />
            </button>
            <button type="button" onClick={triggerPrev} className="p-1 text-zinc-300 hover:text-white active:scale-90 transition-transform">
              <SkipBack size={18} className="fill-current" />
            </button>
            <button
              type="button"
              onClick={togglePlayPause}
              className="w-8 h-8 rounded-full bg-white hover:scale-105 active:scale-95 text-zinc-950 flex items-center justify-center transition-transform"
            >
              {isLoading ? (
                <Loader2 size={16} className="animate-spin text-zinc-950" />
              ) : isPlaying ? (
                <Pause size={16} className="fill-zinc-950" />
              ) : (
                <Play size={16} className="fill-zinc-950 ml-0.5" />
              )}
            </button>
            <button type="button" onClick={triggerNext} className="p-1 text-zinc-300 hover:text-white active:scale-90 transition-transform">
              <SkipForward size={18} className="fill-current" />
            </button>
            <button
              type="button"
              onClick={cycleRepeat}
              className={`p-1 ${queue.repeat_mode !== 'off' ? 'text-emerald-400' : 'text-zinc-400 hover:text-white'}`}
            >
              {queue.repeat_mode === 'one' ? <Repeat1 size={15} /> : <Repeat size={15} />}
            </button>
          </div>
          <div className="w-full flex items-center gap-2">
            <span className="text-[11px] text-zinc-400 tabular-nums w-9 text-right">{formatDuration(localTime)}</span>
            <input
              type="range"
              min={0}
              max={Math.max(duration, 1000)}
              value={Math.min(localTime, Math.max(duration, 1000))}
              disabled={duration <= 0}
              onChange={(e) => {
                setScrubbing(true)
                setLocalTime(Number(e.target.value))
              }}
              onPointerUp={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
              onTouchEnd={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
              onKeyUp={(e) => handleSeekCommit(Number((e.target as HTMLInputElement).value))}
              className="flex-1 piano-slider"
            />
            <span className="text-[11px] text-zinc-400 tabular-nums w-9">{formatDuration(duration)}</span>
          </div>
        </div>

        <div className="flex items-center justify-end gap-2">
          <button
            type="button"
            onClick={() => api.setQuietMode(state.quiet_mode === 'acoustic' ? 'quiet' : 'acoustic')}
            className={`px-2 py-1 rounded-full text-[11px] font-semibold flex items-center gap-1 border ${
              state.quiet_mode === 'quiet'
                ? 'bg-indigo-500/20 border-indigo-400/40 text-indigo-300'
                : 'bg-white/6 border-white/10 text-zinc-300'
            }`}
          >
            {state.quiet_mode === 'quiet' ? <Headphones size={12} /> : <Music size={12} />}
            <span>{state.quiet_mode === 'quiet' ? 'Quiet' : 'Acoustic'}</span>
          </button>

          <button
            type="button"
            onClick={onOpenQueue}
            title="Up Next Queue"
            className="p-1.5 rounded-full text-zinc-400 hover:text-white relative"
          >
            <ListMusic size={16} />
            {queue.up_next.length > 0 && (
              <span className="absolute -top-0.5 -right-0.5 min-w-[14px] h-3.5 px-1 rounded-full bg-emerald-500 text-zinc-950 text-[9px] font-bold flex items-center justify-center">
                {queue.up_next.length}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={onOpenControls}
            title="Piano Studio"
            className="p-1.5 rounded-full text-zinc-400 hover:text-white"
          >
            <SlidersHorizontal size={16} />
          </button>

          <div className="flex items-center gap-1.5 w-36 lg:w-44">
            <button
              type="button"
              onClick={() => stepVolume(-1)}
              title="Quieter (fine step)"
              className="p-1 rounded-full text-zinc-400 hover:text-white hover:bg-white/10 shrink-0"
            >
              <Minus size={13} />
            </button>
            <input
              type="range"
              min={0}
              max={100}
              value={sliderPct}
              onChange={(e) => handleSliderChange(Number(e.target.value))}
              className="flex-1 piano-slider"
              title={isAcoustic ? `Acoustic Volume: ${localVol}/127 (0 = Softest)` : `Quiet Volume: ${localVol}/127`}
            />
            <button
              type="button"
              onClick={() => stepVolume(1)}
              title="Louder (fine step)"
              className="p-1 rounded-full text-zinc-400 hover:text-white hover:bg-white/10 shrink-0"
            >
              <Plus size={13} />
            </button>
            <span className="text-[10px] font-semibold tabular-nums text-zinc-400 w-7 text-right shrink-0">
              {localVol === 0 && !isAcoustic ? <VolumeX size={13} /> : localVol}
            </span>
          </div>
        </div>
      </footer>
    </>
  )
}
