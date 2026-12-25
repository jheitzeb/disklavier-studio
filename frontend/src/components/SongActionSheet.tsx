import React, { useEffect, useRef, useState } from 'react'
import {
  Play,
  ListStart,
  ListPlus,
  Heart,
  Plus,
  User,
  Disc3,
  ArrowUp,
  ArrowDown,
  Trash2,
  X,
} from 'lucide-react'
import type { Song } from '../types'
import { Artwork } from './Artwork'

interface SongActionSheetProps {
  song: Song | null
  onClose: () => void
  onPlay: (song: Song) => void
  onPlayNext: (song: Song) => void
  onAddToQueue: (song: Song) => void
  onToggleFavorite: (song: Song) => void
  onAddToPlaylist: (song: Song) => void
  onOpenArtist?: (artist: string) => void
  onOpenAlbum?: (source: string, albumId: number) => void
  // Optional playlist-specific actions
  onMoveUp?: () => void
  onMoveDown?: () => void
  onRemoveFromPlaylist?: () => void
  onDeleteSong?: (song: Song) => void
}

export const SongActionSheet: React.FC<SongActionSheetProps> = ({
  song,
  onClose,
  onPlay,
  onPlayNext,
  onAddToQueue,
  onToggleFavorite,
  onAddToPlaylist,
  onOpenArtist,
  onOpenAlbum,
  onMoveUp,
  onMoveDown,
  onRemoveFromPlaylist,
  onDeleteSong,
}) => {
  const [dragY, setDragY] = useState(0)
  const startY = useRef(0)

  useEffect(() => {
    if (!song) return
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [song, onClose])

  if (!song) return null

  const ActionItem: React.FC<{
    icon: React.ReactNode
    label: string
    danger?: boolean
    onClick: () => void
  }> = ({ icon, label, danger, onClick }) => (
    <button
      type="button"
      onClick={() => {
        onClick()
        onClose()
      }}
      className={`w-full flex items-center gap-3.5 px-4 py-3 text-left text-[15px] font-medium transition-colors active:bg-white/10 hover:bg-white/[0.06] ${
        danger ? 'text-rose-400' : 'text-zinc-100'
      }`}
    >
      <span className={danger ? 'text-rose-400' : 'text-zinc-400'}>{icon}</span>
      <span>{label}</span>
    </button>
  )

  return (
    <div
      className="fixed inset-0 z-[55] bg-black/75 backdrop-blur-xs flex items-end sm:items-center justify-center animate-sheet-fade"
      onClick={onClose}
    >
      <div
        onTouchStart={(e) => {
          if (e.touches.length === 1) startY.current = e.touches[0].clientY
        }}
        onTouchMove={(e) => {
          if (e.touches.length === 1 && startY.current) {
            const dy = e.touches[0].clientY - startY.current
            if (dy > 0) setDragY(Math.min(260, dy * 0.85))
          }
        }}
        onTouchEnd={() => {
          if (dragY > 75) onClose()
          setDragY(0)
          startY.current = 0
        }}
        style={{
          transform: dragY > 0 ? `translateY(${dragY}px)` : undefined,
          transition: dragY > 0 ? 'none' : 'transform 0.22s cubic-bezier(0.22, 1, 0.36, 1)',
        }}
        className="w-full sm:max-w-sm bg-[#1c1c1e] border-t sm:border border-white/10 rounded-t-2xl sm:rounded-2xl shadow-2xl overflow-hidden pb-safe animate-sheet-up"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Drag handle (mobile) */}
        <div className="sm:hidden flex justify-center pt-2.5 pb-1">
          <div className="w-9 h-1 rounded-full bg-white/20" />
        </div>

        {/* Song Header */}
        <div className="flex items-center gap-3 px-4 py-3 border-b border-white/8">
          <Artwork
            seed={song.album_title || song.title}
            src={song.artwork_url}
            resolve={{ title: song.title, artist: song.artist, album: song.album_title, song_uid: song.uid }}
            genre={song.primary_genre}
            size="md"
            rounded="md"
          />
          <div className="min-w-0 flex-1">
            <div className="text-[15px] font-semibold text-white leading-snug line-clamp-2">
              {song.title}
            </div>
            <div className="text-xs text-zinc-400 truncate mt-0.5">
              {song.artist || song.album_title}
              {song.artist && song.album_title ? ` • ${song.album_title}` : ''}
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-full text-zinc-400 hover:text-white hover:bg-white/10 shrink-0"
          >
            <X size={18} />
          </button>
        </div>

        {/* Action List */}
        <div className="py-1.5 divide-y divide-white/[0.04]">
          <div>
            <ActionItem icon={<Play size={19} />} label="Play Now" onClick={() => onPlay(song)} />
            <ActionItem icon={<ListStart size={19} />} label="Play Next" onClick={() => onPlayNext(song)} />
            <ActionItem icon={<ListPlus size={19} />} label="Add to Queue" onClick={() => onAddToQueue(song)} />
          </div>

          <div>
            <ActionItem
              icon={<Heart size={19} className={song.is_favorite ? 'fill-emerald-400 text-emerald-400' : ''} />}
              label={song.is_favorite ? 'Remove from Liked Songs' : 'Save to Liked Songs'}
              onClick={() => onToggleFavorite(song)}
            />
            <ActionItem
              icon={<Plus size={19} />}
              label="Add to Playlist..."
              onClick={() => onAddToPlaylist(song)}
            />
          </div>

          {(song.artist || song.album_title) && (
            <div>
              {song.artist && onOpenArtist && (
                <ActionItem
                  icon={<User size={19} />}
                  label={`Go to Artist (${song.artist})`}
                  onClick={() => onOpenArtist(song.artist)}
                />
              )}
              {onOpenAlbum && (
                <ActionItem
                  icon={<Disc3 size={19} />}
                  label={`Go to Album`}
                  onClick={() => onOpenAlbum(song.source, song.album_id)}
                />
              )}
            </div>
          )}

          {(onMoveUp || onMoveDown || onRemoveFromPlaylist) && (
            <div>
              {onMoveUp && (
                <ActionItem icon={<ArrowUp size={19} />} label="Move Up in Playlist" onClick={onMoveUp} />
              )}
              {onMoveDown && (
                <ActionItem icon={<ArrowDown size={19} />} label="Move Down in Playlist" onClick={onMoveDown} />
              )}
              {onRemoveFromPlaylist && (
                <ActionItem
                  icon={<Trash2 size={19} />}
                  label="Remove from Playlist"
                  danger
                  onClick={onRemoveFromPlaylist}
                />
              )}
            </div>
          )}

          {onDeleteSong && (
            <div>
              <ActionItem
                icon={<Trash2 size={19} />}
                label={
                  song.source === 'network'
                    ? 'Delete Permanently from Piano & Library'
                    : 'Delete Permanently from Library'
                }
                danger
                onClick={() => onDeleteSong(song)}
              />
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
