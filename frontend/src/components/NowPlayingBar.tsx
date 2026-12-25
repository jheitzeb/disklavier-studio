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
} from 'lucide-react'
import type { PianoState, QueueState, Song } from '../types'
import { api, formatDuration } from '../api'
import { Artwork } from './Artwork'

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
  onOpenControls: () => void
  onOpenQueue: () => void
  onToggleFavorite: (song: Song) => void
  onAddToPlaylist: (song: Song) => void
  onOpenArtist: (artist: string) => void
  onOpenAlbum: (source: string, albumId: number) => void
  onNotify?: (msg: string) => void
}

export const NowPlayingBar: React.FC<NowPlayingBarProps> = ({
  state,
  queue,
  loading = false,
  optimisticSong = null,
  onOpenControls,
  onOpenQueue,
  onToggleFavorite,
  onAddToPlaylist,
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
  const volTimer = useRef<number | null>(null)
  const volGuardUntil = useRef<number>(0)
  const seekGuardUntil = useRef<number>(0)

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

  return (
    <>
      {/* Full-screen Expanded Now Playing Sheet */}
      {expanded && (
        <div className="fixed inset-0 z-50 bg-gradient-to-b from-[#1f2630] via-[#121212] to-[#0b0b0d] flex flex-col px-5 pt-4 pb-safe overflow-y-auto">
          <div className="flex items-center justify-between mb-3">
            <button
              type="button"
              onClick={() => setExpanded(false)}
              className="p-2 -ml-2 rounded-full text-zinc-300 hover:bg-white/10"
            >
              <ChevronDown size={24} />
            </button>
            <div className="text-center min-w-0 px-2">
              <div className="text-[10px] uppercase tracking-widest text-zinc-400 font-semibold">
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
              className="p-2 -mr-2 rounded-full text-zinc-300 hover:bg-white/10"
              title="Sound & Piano Controls"
            >
              <SlidersHorizontal size={19} />
            </button>
          </div>

          <div className="flex-1 flex flex-col items-center justify-center max-w-sm mx-auto w-full gap-4">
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
                  className="text-sm text-zinc-400 hover:text-white truncate block"
                >
                  {currentSong?.artist || currentSong?.album_title || 'Pick any song to play'}
                </button>
              </div>
              {currentSong && (
                <div className="flex items-center shrink-0">
                  <button
                    type="button"
                    onClick={() => onToggleFavorite(currentSong)}
                    className={`p-2 rounded-full ${
                      currentSong.is_favorite ? 'text-emerald-400' : 'text-zinc-400 hover:text-white'
                    }`}
                  >
                    <Heart size={20} className={currentSong.is_favorite ? 'fill-emerald-400' : ''} />
                  </button>
                  <button
                    type="button"
                    onClick={() => onAddToPlaylist(currentSong)}
                    className="p-2 rounded-full text-zinc-400 hover:text-white"
                  >
                    <Plus size={20} />
                  </button>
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
                onClick={() => api.prev()}
                className="p-2.5 rounded-full text-white hover:bg-white/10"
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
                onClick={() => api.next()}
                className="p-2.5 rounded-full text-white hover:bg-white/10"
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

      {/* Tight Spotify-style Mobile Mini Player (sits cleanly above bottom tab bar) */}
      <div className="md:hidden fixed bottom-[54px] inset-x-2 z-40">
        <div
          onClick={() => setExpanded(true)}
          className="bg-[#232730]/95 backdrop-blur-xl border border-white/10 rounded-lg shadow-2xl overflow-hidden"
        >
          <div className="flex items-center gap-2.5 px-2 py-1.5">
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
            <div className="min-w-0 flex-1">
              <div className="text-[13px] font-semibold text-white truncate leading-tight">
                {currentSong?.title || (isLoading ? 'Loading...' : state.connected ? 'Piano Ready' : 'Connecting...')}
              </div>
              <div className="text-[11px] text-zinc-400 truncate leading-tight mt-0.5">
                {currentSong?.artist || currentSong?.album_title || state.friendly_name}
              </div>
            </div>
            <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
              {currentSong && (
                <button
                  type="button"
                  onClick={() => onToggleFavorite(currentSong)}
                  className={`p-2 rounded-full ${
                    currentSong.is_favorite ? 'text-emerald-400' : 'text-zinc-300'
                  }`}
                >
                  <Heart size={18} className={currentSong.is_favorite ? 'fill-emerald-400' : ''} />
                </button>
              )}
              <button
                type="button"
                onClick={togglePlayPause}
                className="p-2 rounded-full text-white active:scale-90 transition-transform"
              >
                {isLoading ? (
                  <Loader2 size={21} className="animate-spin text-emerald-400" />
                ) : isPlaying ? (
                  <Pause size={21} className="fill-white" />
                ) : (
                  <Play size={21} className="fill-white" />
                )}
              </button>
            </div>
          </div>
          <div className="h-[2px] bg-white/10 w-full">
            <div className="h-full bg-white transition-all duration-300" style={{ width: `${progressPct}%` }} />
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
            <button
              type="button"
              onClick={() => onToggleFavorite(currentSong)}
              className={`p-1.5 rounded-full ${
                currentSong.is_favorite ? 'text-emerald-400' : 'text-zinc-400 hover:text-white'
              }`}
            >
              <Heart size={15} className={currentSong.is_favorite ? 'fill-emerald-400' : ''} />
            </button>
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
            <button type="button" onClick={() => api.prev()} className="p-1 text-zinc-300 hover:text-white">
              <SkipBack size={18} className="fill-current" />
            </button>
            <button
              type="button"
              onClick={togglePlayPause}
              className="w-8 h-8 rounded-full bg-white hover:scale-105 text-zinc-950 flex items-center justify-center transition-transform"
            >
              {isLoading ? (
                <Loader2 size={16} className="animate-spin text-zinc-950" />
              ) : isPlaying ? (
                <Pause size={16} className="fill-zinc-950" />
              ) : (
                <Play size={16} className="fill-zinc-950 ml-0.5" />
              )}
            </button>
            <button type="button" onClick={() => api.next()} className="p-1 text-zinc-300 hover:text-white">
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
