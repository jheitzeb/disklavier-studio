import React from 'react'
import { MoreHorizontal, Heart, ArrowUp, ArrowDown, Trash2 } from 'lucide-react'
import type { Song } from '../types'
import { formatDuration } from '../api'
import { Artwork } from './Artwork'

interface SongRowProps {
  song: Song
  index?: number
  isPlaying?: boolean
  isCurrent?: boolean
  showArtwork?: boolean
  showAlbum?: boolean
  editMode?: boolean
  onPlay: (song: Song) => void
  onMore: (song: Song) => void
  // Only shown when editMode is true inside a custom playlist
  onMoveUp?: () => void
  onMoveDown?: () => void
  onRemoveFromPlaylist?: () => void
}

export const SongRow: React.FC<SongRowProps> = ({
  song,
  index,
  isPlaying = false,
  isCurrent = false,
  showArtwork = true,
  showAlbum = false,
  editMode = false,
  onPlay,
  onMore,
  onMoveUp,
  onMoveDown,
  onRemoveFromPlaylist,
}) => {
  return (
    <div
      onClick={() => onPlay(song)}
      className={`group flex items-center gap-2.5 px-2 py-1.5 rounded-lg cursor-pointer transition-colors ${
        isCurrent
          ? 'bg-white/[0.07]'
          : 'hover:bg-white/[0.06] active:bg-white/[0.10]'
      }`}
    >
      {/* Compact thumbnail (36x36) OR minimal track number inside albums */}
      {showArtwork ? (
        <div className="relative shrink-0">
          <Artwork
            seed={song.album_title || song.title}
            src={song.artwork_url}
            resolve={{
              title: song.title,
              artist: song.artist,
              album: song.album_title,
              song_uid: song.uid,
            }}
            genre={song.primary_genre}
            kind={song.source === 'network' ? 'network' : 'song'}
            size="xs"
            rounded="sm"
          />
          {isCurrent && isPlaying && (
            <div className="absolute inset-0 bg-black/55 rounded flex items-center justify-center">
              <div className="flex items-end gap-[2px] h-3">
                <span className="w-[2.5px] h-full bg-emerald-400 rounded-full origin-bottom eq-bar-1" />
                <span className="w-[2.5px] h-full bg-emerald-400 rounded-full origin-bottom eq-bar-2" />
                <span className="w-[2.5px] h-full bg-emerald-400 rounded-full origin-bottom eq-bar-3" />
              </div>
            </div>
          )}
        </div>
      ) : index !== undefined ? (
        <div className="w-6 text-center shrink-0 flex items-center justify-center">
          {isCurrent && isPlaying ? (
            <div className="flex items-end gap-[2px] h-3">
              <span className="w-[2.5px] h-full bg-emerald-400 rounded-full origin-bottom eq-bar-1" />
              <span className="w-[2.5px] h-full bg-emerald-400 rounded-full origin-bottom eq-bar-2" />
              <span className="w-[2.5px] h-full bg-emerald-400 rounded-full origin-bottom eq-bar-3" />
            </div>
          ) : (
            <span
              className={`text-xs tabular-nums ${
                isCurrent ? 'text-emerald-400 font-semibold' : 'text-zinc-500'
              }`}
            >
              {index + 1}
            </span>
          )}
        </div>
      ) : null}

      {/* Full-width Title & Artist — maximum readability on phone screens */}
      <div className="min-w-0 flex-1">
        <div
          className={`text-[14px] leading-tight font-medium truncate ${
            isCurrent ? 'text-emerald-400' : 'text-zinc-100'
          }`}
        >
          {song.title}
        </div>
        <div className="flex items-center gap-1.5 text-[12px] leading-tight text-zinc-400 truncate mt-0.5">
          {song.is_favorite && (
            <Heart size={10} className="shrink-0 text-emerald-400 fill-emerald-400" />
          )}
          <span className="truncate">
            {song.artist || song.album_title}
            {showAlbum && song.artist && song.album_title ? ` • ${song.album_title}` : ''}
          </span>
        </div>
      </div>

      {/* Right side: ONLY duration (desktop) + single clean "..." button (or compact edit controls in Edit Mode) */}
      <div className="flex items-center gap-1 shrink-0" onClick={(e) => e.stopPropagation()}>
        {editMode ? (
          <>
            {onMoveUp && (
              <button
                type="button"
                onClick={onMoveUp}
                className="p-1.5 rounded-full text-zinc-400 hover:text-white hover:bg-white/10"
                title="Move up"
              >
                <ArrowUp size={15} />
              </button>
            )}
            {onMoveDown && (
              <button
                type="button"
                onClick={onMoveDown}
                className="p-1.5 rounded-full text-zinc-400 hover:text-white hover:bg-white/10"
                title="Move down"
              >
                <ArrowDown size={15} />
              </button>
            )}
            {onRemoveFromPlaylist && (
              <button
                type="button"
                onClick={onRemoveFromPlaylist}
                className="p-1.5 rounded-full text-rose-400 hover:bg-rose-500/15"
                title="Remove"
              >
                <Trash2 size={15} />
              </button>
            )}
          </>
        ) : (
          <>
            <span className="hidden sm:inline-block text-[12px] text-zinc-500 tabular-nums mr-1">
              {formatDuration(song.duration_ms)}
            </span>
            <button
              type="button"
              onClick={() => onMore(song)}
              aria-label="More options"
              className="p-1.5 rounded-full text-zinc-400 hover:text-white active:bg-white/10 transition-colors"
            >
              <MoreHorizontal size={18} />
            </button>
          </>
        )}
      </div>
    </div>
  )
}
