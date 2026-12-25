import React, { useEffect, useRef, useState } from 'react'
import {
  Play,
  Shuffle,
  Search,
  Plus,
  Trash2,
  Edit3,
  Check,
  X,
  UploadCloud,
  ChevronLeft,
  ArrowUpDown,
  Clock,
  Heart,
  Sparkles,
} from 'lucide-react'
import type { CustomPlaylist, Song } from '../types'
import { api } from '../api'
import { Artwork } from './Artwork'
import { SongRow } from './SongRow'

interface PlaylistDetailViewProps {
  playlistId: number
  currentSongUid?: string
  isPlaying: boolean
  onBack: () => void
  onDeleted: () => void
  onChanged: () => void
  onPlayContext: (
    payload: {
      context_type: 'custom_playlist'
      playlist_id: number
      start_song_uid?: string
      start_song_filename?: string
      shuffle?: boolean
    },
    clickedSong?: Song
  ) => void
  onSwipeQueue?: (song: Song) => void
  onMoreSong: (
    song: Song,
    playlistActions?: { onMoveUp?: () => void; onMoveDown?: () => void; onRemove?: () => void }
  ) => void
  onNotify: (msg: string) => void
}

export const PlaylistDetailView: React.FC<PlaylistDetailViewProps> = ({
  playlistId,
  currentSongUid,
  isPlaying,
  onBack,
  onDeleted,
  onChanged,
  onPlayContext,
  onSwipeQueue,
  onMoreSong,
  onNotify,
}) => {
  const [playlist, setPlaylist] = useState<CustomPlaylist | null>(null)
  const [loading, setLoading] = useState(true)
  const [editingMeta, setEditingMeta] = useState(false)
  const [editOrder, setEditOrder] = useState(false)
  const [editName, setEditName] = useState('')
  const [editDesc, setEditDesc] = useState('')
  const [addQuery, setAddQuery] = useState('')
  const [addFilter, setAddFilter] = useState<'recent' | 'all' | 'network' | 'favorites'>('recent')
  const [addResults, setAddResults] = useState<Song[]>([])
  const [recentSongs, setRecentSongs] = useState<Song[]>([])
  const [favoriteSongs, setFavoriteSongs] = useState<Song[]>([])
  const [searching, setSearching] = useState(false)
  const [savingToPiano, setSavingToPiano] = useState(false)
  const addSectionRef = useRef<HTMLDivElement | null>(null)

  const load = async () => {
    setLoading(true)
    try {
      const data = await api.getPlaylist(playlistId)
      setPlaylist(data)
      setEditName(data.name)
      setEditDesc(data.description || '')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    api.getRecentlyAdded(40).then((r) => setRecentSongs(r.songs || [])).catch(() => {})
    api.getFavorites().then((r) => setFavoriteSongs(r.songs || [])).catch(() => {})
  }, [playlistId])

  useEffect(() => {
    const q = addQuery.trim()
    if (!q) {
      setAddResults([])
      return
    }
    if (addFilter === 'favorites') {
      const ql = q.toLowerCase()
      setAddResults(
        favoriteSongs.filter(
          (s) =>
            s.title.toLowerCase().includes(ql) ||
            (s.artist || '').toLowerCase().includes(ql) ||
            (s.album_title || '').toLowerCase().includes(ql)
        )
      )
      return
    }
    const timer = window.setTimeout(async () => {
      setSearching(true)
      try {
        const src = addFilter === 'network' || addFilter === 'recent' ? 'network' : 'all'
        const res = await api.search(q, src, 'all', 25)
        setAddResults(res.songs)
      } finally {
        setSearching(false)
      }
    }, 150)
    return () => window.clearTimeout(timer)
  }, [addQuery, addFilter, favoriteSongs])

  if (loading || !playlist) {
    return <div className="py-16 text-center text-zinc-400 text-sm">Loading playlist...</div>
  }

  const songs = playlist.songs || []

  const handleSaveMeta = async (e: React.FormEvent) => {
    e.preventDefault()
    const updated = await api.updatePlaylist(playlist.id, {
      name: editName,
      description: editDesc,
    })
    setPlaylist(updated)
    setEditingMeta(false)
    onChanged()
    onNotify('Playlist updated')
  }

  const handleDelete = async () => {
    if (!window.confirm(`Delete playlist "${playlist.name}"?`)) return
    await api.deletePlaylist(playlist.id)
    onChanged()
    onDeleted()
    onNotify(`Deleted "${playlist.name}"`)
  }

  const handleAddTrack = async (song: Song) => {
    const updated = await api.addSongsToPlaylist(playlist.id, [song.uid])
    setPlaylist(updated)
    onChanged()
    onNotify(`Added "${song.title}"`)
  }

  const handleRemoveTrack = async (trackRowId?: number) => {
    if (!trackRowId) return
    const updated = await api.removeTrackFromPlaylist(playlist.id, trackRowId)
    setPlaylist(updated)
    onChanged()
  }

  const handleMove = async (idx: number, delta: number) => {
    const target = idx + delta
    if (target < 0 || target >= songs.length) return
    const copy = [...songs]
    const [item] = copy.splice(idx, 1)
    copy.splice(target, 0, item)
    const ids = copy.map((s) => s.track_row_id!).filter(Boolean)
    const updated = await api.reorderPlaylist(playlist.id, ids)
    setPlaylist(updated)
  }

  const handleSaveToPiano = async () => {
    setSavingToPiano(true)
    try {
      const res = await api.savePlaylistToPiano(playlist.id)
      onNotify(`Saved to Disklavier (${res.songs_added} songs)`)
    } catch (err: any) {
      onNotify(err.message || 'Could not save to piano')
    } finally {
      setSavingToPiano(false)
    }
  }

  return (
    <div className="pb-8">
      {/* Edge-to-edge tight Spotify-style header */}
      <div
        className="-mx-3 sm:-mx-6 px-3 sm:px-6 pt-2 pb-4"
        style={{
          background: `linear-gradient(180deg, ${playlist.color}55 0%, #121212 100%)`,
        }}
      >
        <div className="flex items-center justify-between mb-3">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1 -ml-1.5 px-1.5 py-1 rounded-full text-zinc-200 hover:bg-white/10 text-sm font-medium"
          >
            <ChevronLeft size={20} /> Playlists
          </button>
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setEditingMeta((v) => !v)}
              className="p-2 rounded-full text-zinc-300 hover:text-white hover:bg-white/10"
              title="Rename playlist"
            >
              <Edit3 size={16} />
            </button>
            <button
              type="button"
              onClick={handleDelete}
              className="p-2 rounded-full text-zinc-300 hover:text-rose-400 hover:bg-white/10"
              title="Delete playlist"
            >
              <Trash2 size={16} />
            </button>
          </div>
        </div>

        {/* Compact horizontal artwork + metadata (tracks start right below!) */}
        <div className="flex items-center gap-3.5">
          <Artwork
            seed={playlist.name}
            mosaic={playlist.cover_urls}
            color={playlist.color}
            kind="playlist"
            size="lg"
            rounded="lg"
          />
          <div className="min-w-0 flex-1">
            {editingMeta ? (
              <form onSubmit={handleSaveMeta} className="space-y-1.5">
                <input
                  autoFocus
                  type="text"
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                  className="w-full px-2.5 py-1.5 rounded-lg bg-black/50 border border-white/20 text-base font-bold text-white"
                />
                <input
                  type="text"
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  placeholder="Optional description"
                  className="w-full px-2.5 py-1 rounded-lg bg-black/40 border border-white/15 text-xs text-zinc-200"
                />
                <div className="flex gap-1.5">
                  <button
                    type="submit"
                    className="px-3 py-1 rounded-md bg-emerald-500 text-zinc-950 font-bold text-xs flex items-center gap-1"
                  >
                    <Check size={13} /> Save
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditingMeta(false)}
                    className="px-2.5 py-1 rounded-md bg-white/10 text-zinc-200 text-xs flex items-center gap-1"
                  >
                    <X size={13} /> Cancel
                  </button>
                </div>
              </form>
            ) : (
              <>
                <h1 className="text-xl sm:text-3xl font-extrabold tracking-tight text-white leading-tight line-clamp-2">
                  {playlist.name}
                </h1>
                {playlist.description && (
                  <p className="text-xs text-zinc-300/85 line-clamp-1 mt-0.5">{playlist.description}</p>
                )}
                <div className="text-[11px] text-zinc-400 mt-1 font-medium">
                  Playlist • {songs.length} {songs.length === 1 ? 'song' : 'songs'}
                </div>
              </>
            )}
          </div>
        </div>

        {/* Tight Spotify-style control bar: crisp single-line secondary pills left, Shuffle + green circular Play right */}
        <div className="flex items-center justify-between gap-2 mt-3.5">
          <div className="flex items-center gap-1.5 min-w-0 overflow-x-auto no-scrollbar py-0.5">
            <button
              type="button"
              onClick={() => setEditOrder((v) => !v)}
              className={`px-2.5 sm:px-3 py-1.5 rounded-full text-[11px] sm:text-xs font-semibold flex items-center gap-1 border whitespace-nowrap shrink-0 transition-colors ${
                editOrder
                  ? 'bg-emerald-500/20 border-emerald-400/50 text-emerald-300'
                  : 'bg-white/8 border-white/10 text-zinc-200 hover:bg-white/14'
              }`}
            >
              <ArrowUpDown size={12} /> {editOrder ? 'Done' : 'Edit'}
            </button>
            <button
              type="button"
              disabled={savingToPiano || songs.length === 0}
              onClick={handleSaveToPiano}
              className="px-2.5 sm:px-3 py-1.5 rounded-full bg-white/8 hover:bg-white/14 disabled:opacity-40 border border-white/10 text-zinc-200 text-[11px] sm:text-xs font-semibold flex items-center gap-1 whitespace-nowrap shrink-0"
            >
              <UploadCloud size={12} />
              <span className="sm:hidden">{savingToPiano ? 'Saving...' : 'Save'}</span>
              <span className="hidden sm:inline">{savingToPiano ? 'Saving...' : 'Save to Piano'}</span>
            </button>
            <button
              type="button"
              onClick={() => addSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })}
              className="px-2.5 sm:px-3 py-1.5 rounded-full bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-400/35 text-emerald-300 text-[11px] sm:text-xs font-semibold flex items-center gap-1 whitespace-nowrap shrink-0"
            >
              <Plus size={12} /> Add Songs
            </button>
          </div>

          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            <button
              type="button"
              disabled={songs.length === 0}
              onClick={() =>
                onPlayContext({ context_type: 'custom_playlist', playlist_id: playlist.id, shuffle: true })
              }
              title="Shuffle playlist"
              className="p-2 rounded-full text-zinc-300 hover:text-white disabled:opacity-40"
            >
              <Shuffle size={20} />
            </button>
            <button
              type="button"
              disabled={songs.length === 0}
              onClick={() =>
                onPlayContext(
                  { context_type: 'custom_playlist', playlist_id: playlist.id, shuffle: false },
                  songs[0]
                )
              }
              title="Play playlist"
              className="w-11 h-11 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-zinc-950 flex items-center justify-center shadow-lg shadow-emerald-500/25 active:scale-95 transition-transform"
            >
              <Play size={20} className="fill-zinc-950 ml-0.5" />
            </button>
          </div>
        </div>
      </div>

      {/* Clean, readable track list */}
      <div className="space-y-0.5 mt-1">
        {songs.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/12 p-6 text-center text-zinc-400 text-xs">
            Empty playlist. Use the search box below to add songs in one tap.
          </div>
        ) : (
          songs.map((song, idx) => (
            <SongRow
              key={`${song.track_row_id}-${song.uid}`}
              song={song}
              index={idx}
              showArtwork
              editMode={editOrder}
              isCurrent={currentSongUid === song.uid}
              isPlaying={isPlaying}
              onPlay={(s) =>
                onPlayContext(
                  {
                    context_type: 'custom_playlist',
                    playlist_id: playlist.id,
                    start_song_uid: s.uid,
                    start_song_filename: s.filename,
                    shuffle: false,
                  },
                  s
                )
              }
              onSwipeQueue={onSwipeQueue}
              onMore={(s) =>
                onMoreSong(s, {
                  onMoveUp: idx > 0 ? () => handleMove(idx, -1) : undefined,
                  onMoveDown: idx < songs.length - 1 ? () => handleMove(idx, 1) : undefined,
                  onRemove: () => handleRemoveTrack(song.track_row_id),
                })
              }
              onMoveUp={idx > 0 ? () => handleMove(idx, -1) : undefined}
              onMoveDown={idx < songs.length - 1 ? () => handleMove(idx, 1) : undefined}
              onRemoveFromPlaylist={() => handleRemoveTrack(song.track_row_id)}
            />
          ))
        )}
      </div>

      {/* Inline "Add songs" with Recently Added, Filter Pills & Fuzzy Search */}
      <div ref={addSectionRef} className="pt-5 mt-5 border-t border-white/8 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-sm font-bold text-white">Add songs to this playlist</div>
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: 'recent', label: 'Recently Added', icon: Clock },
                { id: 'all', label: 'All Library', icon: Search },
                { id: 'network', label: 'YouTube / Added', icon: Sparkles },
                { id: 'favorites', label: 'Liked', icon: Heart },
              ] as const
            ).map((f) => {
              const Icon = f.icon
              const active = addFilter === f.id
              return (
                <button
                  key={f.id}
                  type="button"
                  onClick={() => setAddFilter(f.id)}
                  className={`px-2.5 py-1 rounded-full text-[11px] font-semibold flex items-center gap-1 border transition-colors ${
                    active
                      ? 'bg-emerald-500 text-zinc-950 border-emerald-400'
                      : 'bg-white/6 hover:bg-white/12 text-zinc-300 border-white/10'
                  }`}
                >
                  <Icon size={11} />
                  <span>{f.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div className="relative max-w-lg">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400" />
          <input
            type="text"
            value={addQuery}
            onChange={(e) => {
              const v = e.target.value
              setAddQuery(v)
              if (v.trim() && addFilter === 'recent') {
                setAddFilter('all')
              }
            }}
            placeholder={
              addFilter === 'network'
                ? 'Filter your YouTube & uploaded songs...'
                : addFilter === 'favorites'
                ? 'Filter your liked songs...'
                : 'Search all songs, artists, or genres...'
            }
            className="w-full pl-9 pr-8 py-2 rounded-lg bg-white/[0.08] border border-white/10 text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400"
          />
          {addQuery && (
            <button
              type="button"
              onClick={() => setAddQuery('')}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-white"
            >
              <X size={15} />
            </button>
          )}
        </div>

        {searching && <div className="text-xs text-zinc-400">Searching...</div>}

        {(() => {
          const existingUids = new Set(songs.map((s) => s.uid))
          const q = addQuery.trim()
          const listToShow = q
            ? addResults
            : addFilter === 'favorites'
            ? favoriteSongs.slice(0, 25)
            : addFilter === 'recent' || addFilter === 'network'
            ? recentSongs.slice(0, 25)
            : []

          if (!q && addFilter === 'all') {
            return (
              <div className="text-xs text-zinc-500">
                Type a song, artist, or genre above, or tap <strong className="text-zinc-300">Recently Added</strong> for one-tap additions.
              </div>
            )
          }

          if (listToShow.length === 0 && !searching) {
            return (
              <div className="text-xs text-zinc-500">
                {q
                  ? `No matching songs found for "${q}".`
                  : addFilter === 'favorites'
                  ? 'No liked songs yet. Tap the heart on any song to save it here.'
                  : 'No recently added YouTube or uploaded songs yet.'}
              </div>
            )
          }

          return (
            <div className="space-y-0.5">
              {!q && (addFilter === 'recent' || addFilter === 'network') && (
                <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500 px-2 pb-1">
                  Recently Added to Your Piano ({listToShow.length})
                </div>
              )}
              {listToShow.map((song) => {
                const alreadyIn = existingUids.has(song.uid)
                return (
                  <div
                    key={song.uid}
                    className="flex items-center gap-2.5 px-2 py-1.5 rounded-lg hover:bg-white/[0.06]"
                  >
                    <Artwork
                      seed={song.album_title || song.title}
                      src={song.artwork_url}
                      genre={song.primary_genre}
                      size="xs"
                      rounded="sm"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="text-[14px] font-medium text-white truncate leading-tight">
                        {song.title}
                      </div>
                      <div className="text-[12px] text-zinc-400 truncate leading-tight mt-0.5">
                        {song.artist || song.album_title}
                      </div>
                    </div>
                    {alreadyIn ? (
                      <span className="px-3 py-1 rounded-full bg-emerald-500/15 border border-emerald-400/30 text-emerald-300 font-semibold text-xs flex items-center gap-1 shrink-0">
                        <Check size={12} /> Added
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => handleAddTrack(song)}
                        className="px-3 py-1 rounded-full bg-white/10 hover:bg-emerald-500 hover:text-zinc-950 text-white font-semibold text-xs flex items-center gap-1 transition-colors shrink-0"
                      >
                        <Plus size={13} /> Add
                      </button>
                    )}
                  </div>
                )
              })}
            </div>
          )
        })()}
      </div>
    </div>
  )
}
