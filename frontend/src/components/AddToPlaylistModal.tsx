import React, { useState } from 'react'
import { X, Plus, ListMusic, Check } from 'lucide-react'
import type { CustomPlaylist, Song } from '../types'
import { Artwork } from './Artwork'

const COLOR_SWATCHES = [
  '#10b981',
  '#4f46e5',
  '#db2777',
  '#d97706',
  '#0284c7',
  '#9333ea',
  '#b91c1c',
  '#0f766e',
]

interface AddToPlaylistModalProps {
  song: Song | null
  playlists: CustomPlaylist[]
  onClose: () => void
  onAddToExisting: (playlistId: number, song: Song) => Promise<void>
  onCreateAndAdd: (name: string, color: string, song?: Song) => Promise<void>
  createOnly?: boolean
  resultCount?: number
}

export const AddToPlaylistModal: React.FC<AddToPlaylistModalProps> = ({
  song,
  playlists,
  onClose,
  onAddToExisting,
  onCreateAndAdd,
  createOnly = false,
  resultCount = 0,
}) => {
  const [creating, setCreating] = useState(createOnly || playlists.length === 0)
  const [name, setName] = useState('')
  const [color, setColor] = useState(COLOR_SWATCHES[0])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [addedId, setAddedId] = useState<number | null>(null)

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      await onCreateAndAdd(name.trim(), color, song || undefined)
      onClose()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save playlist.')
    } finally {
      setBusy(false)
    }
  }

  const handlePick = async (pl: CustomPlaylist) => {
    if (!song || busy) return
    setBusy(true)
    setError('')
    try {
      await onAddToExisting(pl.id, song)
      setAddedId(pl.id)
      setTimeout(onClose, 380)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save playlist.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4"
      onClick={onClose}
    >
      <div
        className="w-full sm:max-w-md bg-[#161923] border border-white/10 rounded-t-3xl sm:rounded-2xl shadow-2xl overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-white/10">
          <div className="min-w-0">
            <h3 className="text-base font-bold text-white">
              {createOnly ? 'Create New Playlist' : 'Add to Playlist'}
            </h3>
            {resultCount > 0 && <p className="text-xs text-zinc-400 mt-0.5">{resultCount} songs from search</p>}
            {song && (
              <p className="text-xs text-zinc-400 truncate mt-0.5">
                {song.title} {song.artist ? `- ${song.artist}` : ''}
              </p>
            )}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-2 rounded-full text-zinc-400 hover:text-white hover:bg-white/10"
          >
            <X size={18} />
          </button>
        </div>

        <div className="p-5 max-h-[70vh] overflow-y-auto space-y-4">
          {error && <p role="alert" className="text-sm text-rose-300">{error}</p>}
          {!createOnly && (
            <button
              type="button"
              onClick={() => setCreating((v) => !v)}
              className="w-full flex items-center gap-3 px-4 py-3 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 font-medium text-sm transition-colors"
            >
              <div className="w-8 h-8 rounded-lg bg-emerald-500/25 flex items-center justify-center">
                <Plus size={18} />
              </div>
              <span>{creating ? 'Choose Existing Playlist' : 'Create New Playlist'}</span>
            </button>
          )}

          {creating ? (
            <form onSubmit={handleCreate} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-1.5">
                  Playlist Name
                </label>
                <input
                  autoFocus
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Christmas Eve Dinner, Sunday Jazz..."
                  className="w-full px-3.5 py-2.5 rounded-xl bg-black/40 border border-white/15 text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400 text-sm"
                />
              </div>

              <div>
                <label className="block text-xs font-semibold uppercase tracking-wider text-zinc-400 mb-2">
                  Cover Color
                </label>
                <div className="flex items-center gap-2.5 flex-wrap">
                  {COLOR_SWATCHES.map((c) => (
                    <button
                      key={c}
                      type="button"
                      onClick={() => setColor(c)}
                      style={{ backgroundColor: c }}
                      className={`w-8 h-8 rounded-full transition-transform ${
                        color === c ? 'scale-110 ring-2 ring-white ring-offset-2 ring-offset-[#161923]' : 'opacity-80 hover:opacity-100'
                      }`}
                    />
                  ))}
                </div>
              </div>

              <button
                type="submit"
                disabled={!name.trim() || busy}
                className="w-full py-3 rounded-xl bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-zinc-950 font-bold text-sm transition-colors"
              >
                {busy ? 'Saving...' : song ? 'Create & Add Song' : 'Create Playlist'}
              </button>
            </form>
          ) : (
            <div className="space-y-1.5">
              {playlists.length === 0 ? (
                <p className="text-center text-sm text-zinc-500 py-6">
                  No custom playlists yet. Create your first one above!
                </p>
              ) : (
                playlists.map((pl) => (
                  <button
                    key={pl.id}
                    type="button"
                    onClick={() => handlePick(pl)}
                    className="w-full flex items-center gap-3 p-2.5 rounded-xl hover:bg-white/[0.07] transition-colors text-left"
                  >
                    <Artwork seed={pl.name} color={pl.color} kind="playlist" size="sm" rounded="md" />
                    <div className="min-w-0 flex-1">
                      <div className="text-sm font-medium text-white truncate">{pl.name}</div>
                      <div className="text-xs text-zinc-400">{pl.song_count} songs</div>
                    </div>
                    {addedId === pl.id ? (
                      <Check size={18} className="text-emerald-400" />
                    ) : (
                      <ListMusic size={16} className="text-zinc-500" />
                    )}
                  </button>
                ))
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
