import React, { useCallback, useEffect, useRef, useState } from 'react'
import {
  Home,
  Search,
  ListMusic,
  Heart,
  Disc3,
  Users,
  SlidersHorizontal,
  Play,
  Pause,
  Loader2,
  Shuffle,
  Plus,
  X,
  Radio,
  ChevronLeft,
  Copy,
  Trash2,
  Wifi,
  WifiOff,
  RefreshCw,
  Activity,
  Sparkles,
  Download,
  Clock,
  AlertTriangle,
} from 'lucide-react'
import type {
  Album,
  ArtistSummary,
  CustomPlaylist,
  GenreInfo,
  LibraryStats,
  NetworkInfo,
  PianoState,
  QueueState,
  SearchResults,
  Song,
  SyncStatus,
} from './types'
import { api, sourceLabel } from './api'
import { Artwork, GENRE_COLORS } from './components/Artwork'
import { SongRow } from './components/SongRow'
import { SongActionSheet } from './components/SongActionSheet'
import { NowPlayingBar } from './components/NowPlayingBar'
import { AddToPlaylistModal } from './components/AddToPlaylistModal'
import { ControlsPanel } from './components/ControlsPanel'
import { PlaylistDetailView } from './components/PlaylistDetailView'
import { UpdateModal, type UpdateInfo } from './components/UpdateModal'
import { AddMusicView } from './components/AddMusicView'
import { ProcessingQueueView, type ToolkitInstallState, type YouTubeJob } from './components/ProcessingQueueView'

type Route =
  | { view: 'home' }
  | { view: 'search' }
  | { view: 'artists' }
  | { view: 'artist'; artist: string }
  | { view: 'albums'; source?: string }
  | { view: 'album'; source: string; albumId: number }
  | { view: 'genre'; genreId: string }
  | { view: 'playlists' }
  | { view: 'playlist'; playlistId: number }
  | { view: 'favorites' }
  | { view: 'queue' }
  | { view: 'youtube' }
  | { view: 'processing' }
  | { view: 'controls' }

const DEFAULT_STATE: PianoState = {
  connected: false,
  authenticated: false,
  ip: '',
  friendly_name: 'Disklavier Mark IV',
  model_name: 'Disklavier MarkIV',
  power: 'on',
  playback_status: 'stop',
  source_id: '',
  album_id: 0,
  sel_song_no: 0,
  song_id: 0,
  time_ms: 0,
  quiet_mode: 'acoustic',
  volumes: {
    main_acoustic: 60,
    main_quiet: 12,
    main_headphone: 80,
    voice: 100,
    tg: 100,
    audio: 64,
    mic: 0,
  },
  playfunc: {
    trans: 0,
    repeat: 'off',
    tempo: 100,
    right_hand: true,
    left_hand: true,
    pedal: true,
    accompaniment: true,
  },
  last_message: '',
  last_error: '',
  scanning: false,
  last_updated: 0,
  current_song: null,
}

const DEFAULT_QUEUE: QueueState = {
  context_name: '',
  context_type: '',
  current_index: -1,
  total: 0,
  shuffle: false,
  repeat_mode: 'off',
  current: null,
  up_next: [],
  items: [],
}

const DEFAULT_SYNC: SyncStatus = {
  running: false,
  phase: 'idle',
  albums_done: 0,
  albums_total: 0,
  songs_synced: 0,
  current_source: '',
  error: '',
}

const DEFAULT_STATS: LibraryStats = {
  total_albums: 0,
  synced_albums: 0,
  total_songs: 0,
  custom_playlists: 0,
  favorites_count: 0,
  by_source: {},
}

export default function App() {
  const [route, setRoute] = useState<Route>({ view: 'home' })
  const [historyStack, setHistoryStack] = useState<Route[]>([])
  const [homeFilter, setHomeFilter] = useState<'all' | 'playlists' | 'genres' | 'artists'>('all')

  const [pianoState, setPianoState] = useState<PianoState>(DEFAULT_STATE)
  const [queue, setQueue] = useState<QueueState>(DEFAULT_QUEUE)
  const [sync, setSync] = useState<SyncStatus>(DEFAULT_SYNC)
  const [stats, setStats] = useState<LibraryStats>(DEFAULT_STATS)
  const [network, setNetwork] = useState<NetworkInfo | null>(null)
  const [ytJobs, setYtJobs] = useState<YouTubeJob[]>([])
  const [ytInstallState, setYtInstallState] = useState<ToolkitInstallState | null>(null)

  const [homeData, setHomeData] = useState<{
    genres: GenreInfo[]
    custom_playlists: CustomPlaylist[]
    native_playlists: Album[]
    recent_songs: Song[]
    most_played: Song[]
    top_artists: ArtistSummary[]
    family_albums: Album[]
    favorites_count: number
  } | null>(null)

  const [customPlaylists, setCustomPlaylists] = useState<CustomPlaylist[]>([])
  const [nativePlaylists, setNativePlaylists] = useState<Album[]>([])
  const [playlistFilter, setPlaylistFilter] = useState('')

  const [searchQuery, setSearchQuery] = useState('')
  const [searchSource, setSearchSource] = useState('all')
  const [searchResults, setSearchResults] = useState<SearchResults | null>(null)
  const [searching, setSearching] = useState(false)

  const [artistsList, setArtistsList] = useState<ArtistSummary[]>([])
  const [artistFilter, setArtistFilter] = useState('')
  const [artistDetail, setArtistDetail] = useState<{
    artist: string
    primary_genre: string
    song_count: number
    album_count: number
    artwork_url?: string
    songs: Song[]
    albums: Album[]
  } | null>(null)

  const [albumsList, setAlbumsList] = useState<Album[]>([])
  const [albumsSource, setAlbumsSource] = useState('all')
  const [albumsSort, setAlbumsSort] = useState('title')
  const [albumsFilter, setAlbumsFilter] = useState('')
  const [albumDetail, setAlbumDetail] = useState<{ album: Album; songs: Song[] } | null>(null)

  const [genreDetail, setGenreDetail] = useState<{
    genre: GenreInfo
    albums: Album[]
    total: number
    all_total?: number
    added_count?: number
    sort?: string
    source?: string
    songs: Song[]
  } | null>(null)
  const [genreSort, setGenreSort] = useState<'popular' | 'recent' | 'title'>('popular')
  const [genreSource, setGenreSource] = useState<'all' | 'network'>('all')

  const [favorites, setFavorites] = useState<Song[]>([])

  // Sheets & Modals
  const [actionSheetState, setActionSheetState] = useState<{
    song: Song
    playlistActions?: { onMoveUp?: () => void; onMoveDown?: () => void; onRemove?: () => void }
  } | null>(null)
  const [playlistModalSong, setPlaylistModalSong] = useState<Song | null>(null)
  const [deleteConfirmSong, setDeleteConfirmSong] = useState<Song | null>(null)
  const [deletingSong, setDeletingSong] = useState(false)
  const [showCreatePlaylist, setShowCreatePlaylist] = useState(false)
  const [searchPlaylistSongs, setSearchPlaylistSongs] = useState<Song[]>([])
  const [libraryRevision, setLibraryRevision] = useState(0)
  const [playPending, setPlayPending] = useState(false)
  const [optimisticSong, setOptimisticSong] = useState<Song | null>(null)
  const [isBrowsingQueue, setIsBrowsingQueue] = useState(false)
  const playPendingTimer = useRef<number | null>(null)
  const skipIndexRef = useRef<number | null>(null)
  const skipDebounceRef = useRef<number | null>(null)
  const skipStoppedRef = useRef<boolean>(false)
  const skipBrowsingRef = useRef<boolean>(false)
  const queueItemsRef = useRef<Song[]>([])
  queueItemsRef.current = queue.items
  const [toast, setToast] = useState<string | null>(null)
  const [appInfo, setAppInfo] = useState<{ version: string; commit: string; update_available: boolean } | null>(null)
  const [updateInfo, setUpdateInfo] = useState<UpdateInfo | null>(null)
  const [showUpdateModal, setShowUpdateModal] = useState(false)
  const [updateDismissed, setUpdateDismissed] = useState(false)
  const toastTimer = useRef<number | null>(null)
  const mainRef = useRef<HTMLDivElement | null>(null)
  const desktopSearchRef = useRef<HTMLInputElement | null>(null)

  const notify = useCallback((msg: string) => {
    setToast(msg)
    if (toastTimer.current) window.clearTimeout(toastTimer.current)
    toastTimer.current = window.setTimeout(() => setToast(null), 2800)
  }, [])

  const navigate = useCallback(
    (next: Route) => {
      if (next.view === 'genre' && (route.view !== 'genre' || route.genreId !== next.genreId)) {
        setGenreDetail(null)
        setGenreSource('all')
      }
      setHistoryStack((prev) => [...prev.slice(-20), route])
      setRoute(next)
      mainRef.current?.scrollTo({ top: 0 })
    },
    [route]
  )

  const goBack = useCallback(() => {
    setHistoryStack((prev) => {
      if (prev.length === 0) {
        setRoute({ view: 'home' })
        return []
      }
      const last = prev[prev.length - 1]
      setRoute(last)
      return prev.slice(0, -1)
    })
  }, [])

  const refreshHomeAndPlaylists = useCallback(async () => {
    try {
      const [h, pls] = await Promise.all([api.getHome(), api.getPlaylists()])
      setHomeData(h)
      setStats(h.stats)
      setCustomPlaylists(pls.custom)
      setNativePlaylists(pls.native)
    } catch {
      // ignore
    }
  }, [])

  useEffect(() => {
    api
      .getStatus()
      .then((d) => {
        setPianoState(d.state)
        setQueue(d.queue)
        setSync(d.sync)
        setStats(d.stats)
        setNetwork(d.network)
        if (d.app) setAppInfo(d.app)
        if (d.update) setUpdateInfo(d.update)
      })
      .catch(() => {})
    refreshHomeAndPlaylists()
    fetch('/api/youtube/status')
      .then((r) => r.json())
      .then((d) => {
        if (d.jobs) setYtJobs(d.jobs)
        if (d.install) setYtInstallState(d.install)
      })
      .catch(() => {})

    let ws: WebSocket | null = null
    let closed = false
    let retryTimer: number | null = null

    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      ws = new WebSocket(`${proto}//${window.location.host}/ws`)
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'snapshot') {
            setPianoState(msg.data.state)
            setQueue(msg.data.queue)
            setSync(msg.data.sync)
            setStats(msg.data.stats)
            if (msg.data.youtube_jobs) setYtJobs(msg.data.youtube_jobs)
            if (msg.data.youtube_install) setYtInstallState(msg.data.youtube_install)
            if (msg.data.update) setUpdateInfo(msg.data.update)
          } else if (msg.type === 'state') {
            setPianoState(msg.data)
          } else if (msg.type === 'queue') {
            setQueue(msg.data)
          } else if (msg.type === 'sync') {
            setSync(msg.data)
          } else if (msg.type === 'library_updated') {
            setStats(msg.data)
            setLibraryRevision((revision) => revision + 1)
            refreshHomeAndPlaylists()
          } else if (msg.type === 'youtube_jobs_sync') {
            if (Array.isArray(msg.data)) setYtJobs(msg.data)
          } else if (msg.type === 'update') {
            setUpdateInfo(msg.data)
            setAppInfo((prev) =>
              prev
                ? { ...prev, update_available: Boolean(msg.data?.update_available) }
                : {
                    version: msg.data?.current_version || 'v1.0.13',
                    commit: msg.data?.current_commit || '',
                    update_available: Boolean(msg.data?.update_available),
                  }
            )
          } else if (msg.type === 'youtube_job') {
            setYtJobs((prev) => {
              const exists = prev.some((j) => j.id === msg.data.id)
              if (exists) return prev.map((j) => (j.id === msg.data.id ? msg.data : j))
              return [msg.data, ...prev]
            })
          } else if (msg.type === 'youtube_install') {
            setYtInstallState(msg.data)
          }
        } catch {
          // ignore
        }
      }
      ws.onclose = () => {
        if (!closed) retryTimer = window.setTimeout(connect, 2000)
      }
    }
    connect()
    return () => {
      closed = true
      if (retryTimer) window.clearTimeout(retryTimer)
      ws?.close()
    }
  }, [refreshHomeAndPlaylists])

  useEffect(() => {
    const q = searchQuery.trim()
    setSearchResults(null)
    setSearching(Boolean(q))
    if (!q) return
    let active = true
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.search(q, searchSource, 'all', 75)
        if (active) setSearchResults(res)
      } catch {
        if (active) setSearchResults(null)
      } finally {
        if (active) setSearching(false)
      }
    }, 120)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [searchQuery, searchSource, libraryRevision])

  useEffect(() => {
    if (route.view === 'artists') {
      api.getArtists(artistFilter).then((d) => setArtistsList(d.artists)).catch(() => {})
    } else if (route.view === 'artist') {
      setArtistDetail(null)
      api.getArtistDetail(route.artist).then(setArtistDetail).catch(() => {})
    } else if (route.view === 'albums') {
      const src = route.source || albumsSource
      api.getAlbums(src, albumsSort).then((d) => setAlbumsList(d.albums)).catch(() => {})
    } else if (route.view === 'album') {
      setAlbumDetail(null)
      api.getAlbumDetail(route.source, route.albumId).then(setAlbumDetail).catch(() => {})
    } else if (route.view === 'genre') {
      api.getGenreDetail(route.genreId, 250, genreSort, genreSource).then(setGenreDetail).catch(() => {})
    } else if (route.view === 'favorites') {
      api.getFavorites().then((d) => setFavorites(d.songs)).catch(() => {})
    } else if (route.view === 'playlists') {
      api
        .getPlaylists()
        .then((d) => {
          setCustomPlaylists(d.custom)
          setNativePlaylists(d.native)
        })
        .catch(() => {})
    }
  }, [route, albumsSource, albumsSort, artistFilter, genreSort, genreSource, libraryRevision])

  const handleToggleFavorite = async (song: Song) => {
    const res = await api.toggleFavorite(song.uid)
    const patch = (s: Song) => (s.uid === song.uid ? { ...s, is_favorite: res.is_favorite } : s)
    setHomeData((h) =>
      h
        ? {
            ...h,
            recent_songs: h.recent_songs.map(patch),
            most_played: h.most_played.map(patch),
            favorites_count: h.favorites_count + (res.is_favorite ? 1 : -1),
          }
        : h
    )
    setSearchResults((r) => (r ? { ...r, songs: r.songs.map(patch) } : r))
    setAlbumDetail((a) => (a ? { ...a, songs: a.songs.map(patch) } : a))
    setArtistDetail((a) => (a ? { ...a, songs: a.songs.map(patch) } : a))
    setGenreDetail((g) => (g ? { ...g, songs: g.songs.map(patch) } : g))
    if (route.view === 'favorites') {
      api.getFavorites().then((d) => setFavorites(d.songs))
    }
    notify(res.is_favorite ? `Liked "${song.title}"` : `Removed "${song.title}" from Liked`)
  }

  const handleAddToQueue = async (song: Song, playNext = false) => {
    await api.addToQueue(song.uid, playNext)
    notify(playNext ? `Playing "${song.title}" next` : `Added "${song.title}" to Queue`)
  }

  const handleConfirmDeleteSong = async () => {
    if (!deleteConfirmSong || deletingSong) return
    const target = deleteConfirmSong
    setDeletingSong(true)
    try {
      const res = await api.deleteSong(target.uid)
      const strip = (list: Song[]) => list.filter((s) => s.uid !== target.uid)
      setHomeData((h) =>
        h ? { ...h, recent_songs: strip(h.recent_songs), most_played: strip(h.most_played) } : h
      )
      setSearchResults((r) => (r ? { ...r, songs: strip(r.songs) } : r))
      setAlbumDetail((a) => (a ? { ...a, songs: strip(a.songs) } : a))
      setArtistDetail((a) => (a ? { ...a, songs: strip(a.songs) } : a))
      setGenreDetail((g) => (g ? { ...g, total: Math.max(0, g.total - 1), songs: strip(g.songs) } : g))
      setFavorites((f) => strip(f))
      if (optimisticSong?.uid === target.uid) {
        setOptimisticSong(null)
        setPlayPending(false)
      }
      setDeleteConfirmSong(null)
      refreshHomeAndPlaylists()
      notify(
        res.deleted_from_piano
          ? `Permanently deleted "${target.title}" from your piano and library`
          : `Removed "${target.title}" from your library`
      )
    } catch (err: any) {
      notify(err?.message || 'Could not delete song')
    } finally {
      setDeletingSong(false)
    }
  }

  const triggerPlayPending = useCallback((song?: Song | null) => {
    setPlayPending(true)
    if (song) setOptimisticSong(song)
    if (playPendingTimer.current) window.clearTimeout(playPendingTimer.current)
    playPendingTimer.current = window.setTimeout(() => {
      setPlayPending(false)
      setOptimisticSong(null)
    }, 4500)
  }, [])

  useEffect(() => {
    // Only clear skipIndexRef once the server queue actually catches up to our chosen index (and we aren't actively browsing)
    if (!skipBrowsingRef.current && skipIndexRef.current !== null && queue.current_index === skipIndexRef.current) {
      skipIndexRef.current = null
    }
  }, [queue.current_index])

  useEffect(() => {
    if (skipBrowsingRef.current) return
    if (pianoState.playback_status === 'play') {
      const liveUid = pianoState.current_song?.uid || queue.current?.uid || ''
      // Always clear loading/optimistic overlay once the piano confirms playback (match uid OR time actively advancing)
      if (!optimisticSong || !liveUid || liveUid === optimisticSong.uid || pianoState.time_ms > 800) {
        setPlayPending(false)
        setOptimisticSong(null)
        skipIndexRef.current = null
        if (playPendingTimer.current) window.clearTimeout(playPendingTimer.current)
      }
    }
  }, [pianoState.playback_status, pianoState.song_id, pianoState.time_ms, pianoState.current_song?.uid, queue.current?.uid, optimisticSong])

  const cancelPendingSkipBurst = useCallback(() => {
    if (skipDebounceRef.current) {
      window.clearTimeout(skipDebounceRef.current)
      skipDebounceRef.current = null
    }
    skipIndexRef.current = null
    skipStoppedRef.current = false
    skipBrowsingRef.current = false
    setIsBrowsingQueue(false)
  }, [])

  const handlePlayContext = async (
    payload: Parameters<typeof api.playContext>[0],
    clickedSong?: Song
  ) => {
    cancelPendingSkipBurst()
    if (clickedSong && clickedSong.uid === currentSongUid && !optimisticSong) {
      try {
        if (isPlaying) {
          await api.pause()
          return
        }
        if (pianoState.playback_status === 'pause') {
          await api.play()
          return
        }
      } catch (err: any) {
        notify(err?.message || 'Could not toggle playback')
        return
      }
    }
    triggerPlayPending(clickedSong || null)
    try {
      await api.playContext({
        ...payload,
        start_song_filename: payload.start_song_filename || clickedSong?.filename,
      })
    } catch (err: any) {
      setPlayPending(false)
      setOptimisticSong(null)
      notify(err?.message || 'Could not play song on piano')
    }
  }

  const handlePlaySingle = async (song: Song) => {
    cancelPendingSkipBurst()
    if (song.uid === currentSongUid && !optimisticSong) {
      try {
        if (isPlaying) {
          await api.pause()
          return
        }
        if (pianoState.playback_status === 'pause') {
          await api.play()
          return
        }
      } catch (err: any) {
        notify(err?.message || 'Could not toggle playback')
        return
      }
    }
    triggerPlayPending(song)
    try {
      await api.playSong(song.uid)
    } catch (err: any) {
      setPlayPending(false)
      setOptimisticSong(null)
      notify(err?.message || 'Could not play song on piano')
    }
  }

  const commitPendingSkipNow = useCallback(async () => {
    if (skipDebounceRef.current) {
      window.clearTimeout(skipDebounceRef.current)
      skipDebounceRef.current = null
    }
    const finalIdx = skipIndexRef.current
    skipBrowsingRef.current = false
    skipStoppedRef.current = false
    setIsBrowsingQueue(false)
    if (finalIdx === null) return
    const items = queueItemsRef.current
    const finalSong = items[finalIdx]
    if (!finalSong?.queue_id) {
      skipIndexRef.current = null
      setPlayPending(false)
      setOptimisticSong(null)
      return
    }
    triggerPlayPending(finalSong)
    try {
      await api.jumpQueue(finalSong.queue_id)
    } catch (err: any) {
      skipIndexRef.current = null
      setPlayPending(false)
      setOptimisticSong(null)
      notify(err?.message || 'Could not load song on piano')
    }
  }, [triggerPlayPending, notify])

  const stepQueueDebounced = useCallback(
    (delta: 1 | -1) => {
      const items = queueItemsRef.current
      if (items.length === 0) {
        triggerPlayPending(null)
        ;(delta === 1 ? api.next() : api.prev()).catch((err: any) => {
          setPlayPending(false)
          notify(err?.message || 'Could not skip track')
        })
        return
      }

      // On Prev when not mid-burst and >4s into track, simply restart current track
      if (delta === -1 && skipIndexRef.current === null && pianoState.playback_status === 'play' && pianoState.time_ms > 4000) {
        api.seek(0).catch(() => {})
        return
      }

      const baseIdx =
        skipIndexRef.current !== null
          ? skipIndexRef.current
          : queue.current_index >= 0
          ? queue.current_index
          : 0

      let targetIdx = baseIdx + delta
      if (targetIdx >= items.length) {
        if (queue.repeat_mode === 'all') targetIdx = 0
        else {
          notify('End of queue')
          return
        }
      } else if (targetIdx < 0) {
        if (queue.repeat_mode === 'all') targetIdx = items.length - 1
        else targetIdx = 0
      }

      const targetSong = items[targetIdx]
      if (!targetSong) return

      // 1. Immediately silence the old song ONCE on the first swipe of a burst
      if (!skipStoppedRef.current && pianoState.playback_status === 'play') {
        skipStoppedRef.current = true
        api.stop().catch(() => {})
      }

      // 2. Immediately step the UI at 60fps — keep skipIndexRef locked so fast/medium swipes NEVER snap back
      skipIndexRef.current = targetIdx
      skipBrowsingRef.current = true
      setIsBrowsingQueue(true)
      setOptimisticSong(targetSong)
      setPlayPending(true)
      if (playPendingTimer.current) window.clearTimeout(playPendingTimer.current)
      playPendingTimer.current = window.setTimeout(() => {
        if (!skipBrowsingRef.current) {
          setPlayPending(false)
          setOptimisticSong(null)
          skipIndexRef.current = null
        }
      }, 5000)

      // 3. Wait 650ms after the user finishes swiping through songs, then send ONE non-blocking jump to the piano
      if (skipDebounceRef.current) window.clearTimeout(skipDebounceRef.current)
      skipDebounceRef.current = window.setTimeout(() => {
        commitPendingSkipNow()
      }, 650)
    },
    [queue.current_index, queue.repeat_mode, pianoState.playback_status, pianoState.time_ms, triggerPlayPending, commitPendingSkipNow, notify]
  )

  const handleNextTrack = useCallback(() => {
    stepQueueDebounced(1)
  }, [stepQueueDebounced])

  const handlePrevTrack = useCallback(() => {
    stepQueueDebounced(-1)
  }, [stepQueueDebounced])

  // Spotify desktop keyboard shortcuts: Space (Play/Pause), Cmd+K or / (Search), Cmd+Left/Right (Prev/Next)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null
      const inInput =
        target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable)
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (route.view !== 'search') navigate({ view: 'search' })
        window.setTimeout(() => desktopSearchRef.current?.focus(), 30)
        return
      }
      if (inInput) return
      if (e.key === '/') {
        e.preventDefault()
        if (route.view !== 'search') navigate({ view: 'search' })
        window.setTimeout(() => desktopSearchRef.current?.focus(), 30)
      } else if (e.code === 'Space') {
        e.preventDefault()
        if (pianoState.playback_status === 'play') api.pause()
        else api.play()
      } else if ((e.metaKey || e.ctrlKey) && e.key === 'ArrowRight') {
        e.preventDefault()
        handleNextTrack()
      } else if ((e.metaKey || e.ctrlKey) && e.key === 'ArrowLeft') {
        e.preventDefault()
        handlePrevTrack()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [route.view, navigate, pianoState.playback_status, handleNextTrack, handlePrevTrack])

  const handlePlaySongByUid = async (uid: string, label = 'song') => {
    if (uid === currentSongUid) {
      try {
        if (isPlaying) {
          await api.pause()
          return
        }
        if (pianoState.playback_status === 'pause') {
          await api.play()
          return
        }
      } catch (err: any) {
        notify(err?.message || 'Could not toggle playback')
        return
      }
    }
    triggerPlayPending()
    try {
      await api.playSong(uid)
      notify(`Loading ${label} on piano...`)
    } catch (err: any) {
      setPlayPending(false)
      notify(err?.message || 'Could not play song on piano')
    }
  }

  const openMoreSong = (
    song: Song,
    playlistActions?: { onMoveUp?: () => void; onMoveDown?: () => void; onRemove?: () => void }
  ) => {
    setActionSheetState({ song, playlistActions })
  }

  const currentSongUid = optimisticSong?.uid || pianoState.current_song?.uid || queue.current?.uid
  const isPlaying = !optimisticSong && pianoState.playback_status === 'play'

  const openArtist = (artist: string) => navigate({ view: 'artist', artist })
  const openAlbum = (source: string, albumId: number) => navigate({ view: 'album', source, albumId })

  const activeYtCount = ytJobs.filter(
    (j) =>
      j.status === 'queued' ||
      j.status === 'downloading' ||
      j.status === 'separating' ||
      j.status === 'transcribing' ||
      j.status === 'refining' ||
      j.status === 'packaging' ||
      j.status === 'uploading'
  ).length

  const navItems = [
    { id: 'home', label: 'Home', icon: Home, onClick: () => navigate({ view: 'home' }) },
    { id: 'search', label: 'Search', icon: Search, onClick: () => navigate({ view: 'search' }) },
    { id: 'playlists', label: 'Playlists', icon: ListMusic, onClick: () => navigate({ view: 'playlists' }) },
    { id: 'artists', label: 'Artists', icon: Users, onClick: () => navigate({ view: 'artists' }) },
    { id: 'albums', label: 'Albums', icon: Disc3, onClick: () => navigate({ view: 'albums' }) },
    { id: 'favorites', label: 'Liked Songs', icon: Heart, onClick: () => navigate({ view: 'favorites' }) },
    { id: 'youtube', label: 'Add Music', icon: Plus, onClick: () => navigate({ view: 'youtube' }) },
    { id: 'processing', label: 'Processing', icon: Activity, onClick: () => navigate({ view: 'processing' }) },
    { id: 'controls', label: 'Piano Studio', icon: SlidersHorizontal, onClick: () => navigate({ view: 'controls' }) },
  ]

  const filteredAlbums = albumsFilter.trim()
    ? albumsList.filter(
        (a) =>
          a.title.toLowerCase().includes(albumsFilter.toLowerCase()) ||
          a.primary_artist.toLowerCase().includes(albumsFilter.toLowerCase())
      )
    : albumsList

  const filteredNativePlaylists = playlistFilter.trim()
    ? nativePlaylists.filter((p) => p.title.toLowerCase().includes(playlistFilter.toLowerCase()))
    : nativePlaylists

  const quickSearchChips = [
    'Vince Guaraldi',
    'Christmas',
    'Beatles',
    'Jazz',
    'Chopin',
    'Adele',
    'Broadway',
    'Ben Folds',
    'Einaudi',
    'Billy Joel',
    'RIOPY',
    'Debussy',
  ]

  return (
    <div className="h-[100dvh] w-screen overflow-hidden flex flex-col bg-[#121212] text-zinc-100">
      <div className="flex-1 flex min-h-0 overflow-hidden">
        {/* Desktop Sidebar */}
        <aside className="hidden md:flex flex-col w-60 bg-[#08080a] border-r border-white/8 shrink-0 p-2.5 gap-2">
          <button
            type="button"
            onClick={() => navigate({ view: 'home' })}
            className="flex items-center gap-2.5 px-2.5 py-2 rounded-lg hover:bg-white/[0.04] text-left"
          >
            <img src="/icon.svg" alt="Disklavier" className="w-8 h-8 rounded-lg" />
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-1.5">
                <span className="font-bold tracking-tight text-white text-sm leading-tight truncate">
                  Disklavier Studio
                </span>
                {appInfo?.version && (
                  <span
                    onClick={(e) => {
                      e.stopPropagation()
                      if (updateInfo?.update_available) {
                        setShowUpdateModal(true)
                      } else {
                        navigate({ view: 'controls' })
                      }
                    }}
                    title={`Version ${appInfo.version}${appInfo.commit ? ` (${appInfo.commit})` : ''} - Click for Updates`}
                    className={`px-1.5 py-0.5 rounded text-[9px] font-mono font-semibold shrink-0 transition-colors ${
                      appInfo.update_available || updateInfo?.update_available
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-400/40 animate-pulse'
                        : 'bg-white/8 text-zinc-400 hover:text-zinc-200'
                    }`}
                  >
                    {appInfo.version}
                  </span>
                )}
              </div>
              <div className="text-[11px] flex items-center gap-1.5 mt-0.5">
                <span
                  className={`w-1.5 h-1.5 rounded-full ${
                    pianoState.authenticated ? 'bg-emerald-400' : 'bg-amber-400 animate-pulse'
                  }`}
                />
                <span className="text-zinc-400 truncate">
                  {pianoState.authenticated ? pianoState.friendly_name : 'Connecting...'}
                </span>
              </div>
            </div>
          </button>

          <nav className="space-y-0.5">
            {navItems.map((item) => {
              const Icon = item.icon
              const active =
                route.view === item.id ||
                (item.id === 'artists' && route.view === 'artist') ||
                (item.id === 'albums' && route.view === 'album') ||
                (item.id === 'playlists' && route.view === 'playlist')
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={item.onClick}
                  className={`w-full flex items-center gap-3 px-2.5 py-2 rounded-lg text-[13px] font-semibold transition-colors ${
                    active ? 'bg-white/10 text-white' : 'text-zinc-400 hover:text-white hover:bg-white/[0.05]'
                  }`}
                >
                  <Icon size={17} className={active ? 'text-emerald-400' : ''} />
                  <span className="truncate">{item.label}</span>
                  {item.id === 'favorites' && stats.favorites_count > 0 && (
                    <span className="ml-auto text-[11px] text-zinc-500">{stats.favorites_count}</span>
                  )}
                  {item.id === 'processing' && activeYtCount > 0 && (
                    <span className="ml-auto px-1.5 py-0.5 rounded-full bg-emerald-500/20 text-emerald-300 text-[10px] font-bold animate-pulse">
                      {activeYtCount}
                    </span>
                  )}
                </button>
              )
            })}
          </nav>

          <div className="flex-1 min-h-0 flex flex-col border-t border-white/8 pt-2.5 mt-1">
            <div className="flex items-center justify-between px-2.5 mb-1.5">
              <span className="text-[11px] font-bold uppercase tracking-wider text-zinc-500">
                Your Playlists
              </span>
              <button
                type="button"
                onClick={() => setShowCreatePlaylist(true)}
                title="Create new playlist"
                className="p-1 rounded-md text-zinc-400 hover:text-emerald-400 hover:bg-emerald-500/10"
              >
                <Plus size={15} />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto space-y-0.5 pr-1">
              {customPlaylists.map((pl) => (
                <button
                  key={pl.id}
                  type="button"
                  onClick={() => navigate({ view: 'playlist', playlistId: pl.id })}
                  className={`w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-left transition-colors ${
                    route.view === 'playlist' && route.playlistId === pl.id
                      ? 'bg-white/10 text-white'
                      : 'text-zinc-400 hover:text-white hover:bg-white/[0.04]'
                  }`}
                >
                  <Artwork seed={pl.name} mosaic={pl.cover_urls} color={pl.color} kind="playlist" size="xs" rounded="sm" className="w-6 h-6" />
                  <span className="text-xs font-medium truncate flex-1">{pl.name}</span>
                  <span className="text-[10px] text-zinc-500">{pl.song_count}</span>
                </button>
              ))}
            </div>
          </div>
        </aside>

        {/* Scrollable main canvas — ends cleanly above the mobile mini player & tab bar */}
        <main
          ref={mainRef}
          className="flex-1 overflow-y-auto bg-[#121212] pb-6 md:pb-8"
        >
          {/* Desktop compact top bar only */}
          <header className="hidden md:flex sticky top-0 z-20 backdrop-blur-xl bg-[#121212]/85 border-b border-white/6 px-6 py-2.5 items-center gap-3">
            <div className="relative flex-1 max-w-md">
              <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400" />
              <input
                ref={desktopSearchRef}
                type="text"
                value={searchQuery}
                onFocus={() => {
                  if (route.view !== 'search') navigate({ view: 'search' })
                }}
                onChange={(e) => {
                  setSearchQuery(e.target.value)
                  if (route.view !== 'search') navigate({ view: 'search' })
                }}
                placeholder="Search songs, artists, genres, playlists..."
                className="w-full pl-9 pr-8 py-1.5 rounded-full bg-white/[0.08] hover:bg-white/[0.11] focus:bg-white/[0.12] border border-white/8 focus:border-emerald-400/60 text-xs text-white placeholder-zinc-400 focus:outline-none"
              />
              {searchQuery && (
                <button
                  type="button"
                  onClick={() => setSearchQuery('')}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-white"
                >
                  <X size={14} />
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => navigate({ view: 'controls' })}
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-white/[0.06] hover:bg-white/10 text-[11px] font-medium text-zinc-300 shrink-0 ml-auto"
            >
              {sync.running ? (
                <>
                  <RefreshCw size={12} className="animate-spin text-emerald-400" />
                  <span>Syncing {sync.albums_done}/{sync.albums_total}</span>
                </>
              ) : pianoState.authenticated ? (
                <>
                  <Wifi size={12} className="text-emerald-400" />
                  <span>{pianoState.friendly_name}</span>
                  <span className="text-zinc-500">•</span>
                  <span className="text-zinc-400">{stats.total_songs.toLocaleString()} songs</span>
                </>
              ) : pianoState.scanning ? (
                <>
                  <RefreshCw size={12} className="animate-spin text-amber-400" />
                  <span>Scanning Wi-Fi...</span>
                </>
              ) : (
                <>
                  <WifiOff size={12} className="text-amber-400" />
                  <span>Reconnecting...</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => setShowCreatePlaylist(true)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-emerald-500 hover:bg-emerald-400 text-zinc-950 font-bold text-xs shrink-0"
            >
              <Plus size={14} /> New Playlist
            </button>
          </header>

          <div className="px-3 sm:px-6 pt-3 sm:pt-4 max-w-[1320px] mx-auto">
            {updateInfo?.update_available && !updateDismissed && !updateInfo.is_dev_checkout && (
              <div className="mb-3 rounded-xl bg-gradient-to-r from-emerald-500/18 via-teal-500/14 to-emerald-500/10 border border-emerald-400/35 px-3.5 py-2.5 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 shadow-lg shadow-emerald-500/5">
                <div className="flex items-start sm:items-center gap-2.5 min-w-0">
                  <Sparkles size={16} className="text-emerald-400 shrink-0 mt-0.5 sm:mt-0" />
                  <div className="min-w-0 text-xs">
                    <span className="font-bold text-white">
                      Update Available: {updateInfo.release_name || `Disklavier Studio ${updateInfo.latest_tag}`}
                    </span>
                    {updateInfo.release_notes && (
                      <span className="text-emerald-100/80 ml-1.5 hidden sm:inline">
                        - {updateInfo.release_notes.split('\n').find((l) => l.trim() && !l.trim().startsWith('#'))?.replace(/^[-*•]\s+/, '').slice(0, 95)}
                      </span>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0 pl-6 sm:pl-0">
                  <button
                    type="button"
                    onClick={() => setShowUpdateModal(true)}
                    className="px-3 py-1.5 rounded-full bg-white/12 hover:bg-white/18 text-white font-semibold text-xs"
                  >
                    What&apos;s New
                  </button>
                  <button
                    type="button"
                    onClick={() => setShowUpdateModal(true)}
                    className="px-3.5 py-1.5 rounded-full bg-emerald-500 hover:bg-emerald-400 text-zinc-950 font-bold text-xs inline-flex items-center gap-1"
                  >
                    <Download size={12} /> Update
                  </button>
                  <button
                    type="button"
                    onClick={() => setUpdateDismissed(true)}
                    title="Dismiss for now"
                    className="p-1 rounded-lg text-zinc-400 hover:text-white hover:bg-white/10"
                  >
                    <X size={14} />
                  </button>
                </div>
              </div>
            )}

            {sync.running && (
              <div className="mb-3 rounded-xl bg-emerald-500/12 border border-emerald-500/25 px-3 py-2 flex items-center justify-between gap-3">
                <div className="flex items-center gap-2 min-w-0 text-xs text-emerald-300 font-medium">
                  <RefreshCw size={13} className="animate-spin shrink-0" />
                  <span className="truncate">
                    Syncing {sync.albums_done}/{sync.albums_total} albums ({sync.songs_synced.toLocaleString()} songs)
                  </span>
                </div>
              </div>
            )}

            {!pianoState.authenticated && route.view !== 'controls' && (pianoState.scanning || pianoState.last_error) && (
              <button
                type="button"
                onClick={() => navigate({ view: 'controls' })}
                className="mb-3 w-full text-left rounded-xl bg-amber-500/12 hover:bg-amber-500/18 border border-amber-500/30 px-3.5 py-2.5 flex items-start justify-between gap-3 transition-colors"
              >
                <div className="flex items-start gap-2.5 min-w-0 text-xs text-amber-200 font-medium leading-relaxed">
                  {pianoState.scanning ? (
                    <RefreshCw size={14} className="animate-spin shrink-0 text-amber-400 mt-0.5" />
                  ) : (
                    <WifiOff size={14} className="shrink-0 text-amber-400 mt-0.5" />
                  )}
                  <span className="break-words">
                    {pianoState.scanning
                      ? 'Scanning Wi-Fi for your Disklavier...'
                      : pianoState.last_error || 'Piano disconnected. Tap to reconnect.'}
                  </span>
                </div>
                <span className="text-[11px] font-bold text-amber-300 shrink-0 mt-0.5">Settings &rarr;</span>
              </button>
            )}

            {activeYtCount > 0 && route.view !== 'processing' && (
              <button
                type="button"
                onClick={() => navigate({ view: 'processing' })}
                className="mb-3 w-full text-left rounded-xl bg-emerald-500/12 hover:bg-emerald-500/18 border border-emerald-500/30 px-3.5 py-2 flex items-center justify-between gap-3 transition-colors"
              >
                <div className="flex items-center gap-2 min-w-0 text-xs text-emerald-200 font-medium">
                  <RefreshCw size={13} className="animate-spin shrink-0 text-emerald-400" />
                  <span className="truncate">
                    {activeYtCount} {activeYtCount === 1 ? 'item' : 'items'} in the transcription queue
                  </span>
                </div>
                <span className="text-[11px] font-bold text-emerald-300 shrink-0">View Queue &rarr;</span>
              </button>
            )}

            {/* ==================== HOME VIEW (Tight Spotify Mobile Layout) ==================== */}
            {route.view === 'home' && (
              <div className="space-y-5">
                {/* Spotify-style top filter pill bar (replaces bulky header!) */}
                <div className="flex items-center gap-2 overflow-x-auto no-scrollbar pb-0.5">
                  <button
                    type="button"
                    onClick={() => navigate({ view: 'controls' })}
                    className="w-8 h-8 rounded-full bg-white/10 flex items-center justify-center shrink-0 relative"
                    title="Piano Connection & Studio"
                  >
                    <img src="/icon.svg" alt="Piano" className="w-6 h-6 rounded-full" />
                    <span
                      className={`absolute bottom-0 right-0 w-2 h-2 rounded-full ring-2 ring-[#121212] ${
                        pianoState.authenticated ? 'bg-emerald-400' : 'bg-amber-400'
                      }`}
                    />
                  </button>
                  {[
                    { id: 'all' as const, label: 'All' },
                    { id: 'playlists' as const, label: 'Playlists' },
                    { id: 'genres' as const, label: 'Genres' },
                    { id: 'artists' as const, label: 'Artists' },
                  ].map((pill) => (
                    <button
                      key={pill.id}
                      type="button"
                      onClick={() => setHomeFilter(pill.id)}
                      className={`px-3.5 py-1.5 rounded-full text-xs font-semibold shrink-0 transition-colors ${
                        homeFilter === pill.id
                          ? 'bg-emerald-500 text-zinc-950'
                          : 'bg-[#2a2a2a] text-zinc-200 hover:bg-[#333]'
                      }`}
                    >
                      {pill.label}
                    </button>
                  ))}
                  <button
                    type="button"
                    onClick={() => navigate({ view: 'albums' })}
                    className="px-3.5 py-1.5 rounded-full text-xs font-semibold shrink-0 bg-[#2a2a2a] text-zinc-200 hover:bg-[#333]"
                  >
                    Albums
                  </button>
                </div>

                {/* Tight 2-Column Spotify Quick-Pick Grid (8 items = 4 compact rows!) */}
                {(homeFilter === 'all' || homeFilter === 'playlists') && (
                  <section className="grid grid-cols-2 lg:grid-cols-4 gap-2">
                    <div
                      onClick={() => navigate({ view: 'favorites' })}
                      className="flex items-center gap-2.5 h-12 rounded bg-[#242424] hover:bg-[#2f2f2f] active:bg-[#363636] overflow-hidden cursor-pointer pr-2 transition-colors"
                    >
                      <Artwork seed="liked" kind="favorites" size="md" rounded="none" className="w-12 h-12" />
                      <div className="min-w-0 flex-1 text-[12px] font-bold text-white leading-tight line-clamp-2">
                        Liked Songs
                      </div>
                    </div>

                    {customPlaylists.slice(0, 7).map((pl) => (
                      <div
                        key={pl.id}
                        onClick={() => navigate({ view: 'playlist', playlistId: pl.id })}
                        className="group flex items-center gap-2.5 h-12 rounded bg-[#242424] hover:bg-[#2f2f2f] active:bg-[#363636] overflow-hidden cursor-pointer pr-2 transition-colors"
                      >
                        <Artwork
                          seed={pl.name}
                          mosaic={pl.cover_urls}
                          color={pl.color}
                          kind="playlist"
                          size="md"
                          rounded="none"
                          className="w-12 h-12"
                        />
                        <div className="min-w-0 flex-1 text-[12px] font-bold text-white leading-tight line-clamp-2">
                          {pl.name}
                        </div>
                      </div>
                    ))}
                  </section>
                )}

                {/* Browse by Genre — compact vibrant pills */}
                {(homeFilter === 'all' || homeFilter === 'genres') && homeData && (
                  <section>
                    <h2 className="text-[15px] font-bold text-white mb-2.5">Browse by Genre</h2>
                    <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-2">
                      {homeData.genres.map((g) => (
                        <button
                          key={g.id}
                          type="button"
                          onClick={() => navigate({ view: 'genre', genreId: g.id })}
                          style={{
                            background: `linear-gradient(135deg, ${g.color} 0%, #18181b 125%)`,
                          }}
                          className="h-16 rounded-lg px-3 py-2 text-left flex flex-col justify-between hover:brightness-110 active:scale-[0.98] transition-all"
                        >
                          <div className="font-bold text-[13px] text-white leading-tight truncate">
                            {g.name}
                          </div>
                          <div className="text-[11px] text-white/75">
                            {(g.song_count || 0).toLocaleString()} songs
                          </div>
                        </button>
                      ))}
                    </div>
                  </section>
                )}

                {/* Artists horizontal strip (tight 76px circular real photos!) */}
                {(homeFilter === 'all' || homeFilter === 'artists') && homeData && homeData.top_artists.length > 0 && (
                  <section>
                    <div className="flex items-center justify-between mb-2.5">
                      <h2 className="text-[15px] font-bold text-white">Artists</h2>
                      <button
                        type="button"
                        onClick={() => navigate({ view: 'artists' })}
                        className="text-xs font-semibold text-zinc-400 hover:text-white"
                      >
                        See all
                      </button>
                    </div>
                    <div className="flex gap-3 overflow-x-auto pb-1 -mx-3 px-3 sm:mx-0 sm:px-0">
                      {homeData.top_artists.slice(0, 14).map((a) => (
                        <button
                          key={a.artist}
                          type="button"
                          onClick={() => openArtist(a.artist)}
                          className="w-[82px] shrink-0 flex flex-col items-center text-center group"
                        >
                          <Artwork
                            seed={a.artist}
                            src={a.artwork_url}
                            resolve={{ artist: a.artist, kind: 'artist' }}
                            genre={a.primary_genre}
                            kind="artist"
                            label={a.artist}
                            size="lg"
                            rounded="full"
                            className="w-[74px] h-[74px] mb-1.5 group-hover:scale-105 transition-transform"
                          />
                          <div className="text-[12px] font-medium text-zinc-200 truncate w-full">
                            {a.artist}
                          </div>
                        </button>
                      ))}
                    </div>
                  </section>
                )}

                {/* Recently Played & Most Played — super tight track rows! */}
                {homeFilter === 'all' && homeData && (
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                    {homeData.recent_songs.length > 0 && (
                      <section>
                        <h2 className="text-[15px] font-bold text-white mb-1.5">Recently Played</h2>
                        <div className="space-y-0.5">
                          {homeData.recent_songs.slice(0, 6).map((song) => (
                            <SongRow
                              key={song.uid}
                              song={song}
                              isCurrent={currentSongUid === song.uid}
                              isPlaying={isPlaying}
                              onPlay={handlePlaySingle}
                              onSwipeQueue={(s) => handleAddToQueue(s, false)}
                              onMore={(s) => openMoreSong(s)}
                            />
                          ))}
                        </div>
                      </section>
                    )}

                    {homeData.most_played.length > 0 && (
                      <section>
                        <h2 className="text-[15px] font-bold text-white mb-1.5">Most Played</h2>
                        <div className="space-y-0.5">
                          {homeData.most_played.slice(0, 6).map((song) => (
                            <SongRow
                              key={song.uid}
                              song={song}
                              isCurrent={currentSongUid === song.uid}
                              isPlaying={isPlaying}
                              onPlay={handlePlaySingle}
                              onSwipeQueue={(s) => handleAddToQueue(s, false)}
                              onMore={(s) => openMoreSong(s)}
                            />
                          ))}
                        </div>
                      </section>
                    )}
                  </div>
                )}

                {/* Built-in Piano Playlists horizontal compact strip */}
                {(homeFilter === 'all' || homeFilter === 'playlists') && homeData && homeData.native_playlists.length > 0 && (
                  <section>
                    <div className="flex items-center justify-between mb-2.5">
                      <h2 className="text-[15px] font-bold text-white">Built-in Piano Playlists</h2>
                      <button
                        type="button"
                        onClick={() => navigate({ view: 'playlists' })}
                        className="text-xs font-semibold text-zinc-400 hover:text-white"
                      >
                        All {nativePlaylists.length}
                      </button>
                    </div>
                    <div className="flex gap-2.5 overflow-x-auto pb-1 -mx-3 px-3 sm:mx-0 sm:px-0">
                      {homeData.native_playlists.slice(0, 14).map((pl) => (
                        <button
                          key={pl.uid}
                          type="button"
                          onClick={() => openAlbum(pl.source, pl.album_id)}
                          className="w-[104px] shrink-0 text-left group"
                        >
                          <Artwork
                            seed={pl.title}
                            src={pl.artwork_url}
                            genre={pl.primary_genre}
                            kind="playlist"
                            size="lg"
                            rounded="lg"
                            className="w-[104px] h-[104px] mb-1.5"
                          />
                          <div className="text-[12px] font-semibold text-zinc-100 truncate">
                            {pl.title}
                          </div>
                          <div className="text-[11px] text-zinc-400">{pl.song_count} songs</div>
                        </button>
                      ))}
                    </div>
                  </section>
                )}
              </div>
            )}

            {/* ==================== SEARCH VIEW ==================== */}
            {route.view === 'search' && (
              <div className="space-y-4">
                {/* Mobile Search Input lives cleanly here */}
                <div className="md:hidden relative">
                  <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-zinc-400" />
                  <input
                    autoFocus
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder="What do you want the piano to play?"
                    className="w-full pl-9 pr-9 py-2.5 rounded-lg bg-[#242424] text-sm text-white placeholder-zinc-400 focus:outline-none focus:ring-1 focus:ring-emerald-400"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery('')}
                      className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-400"
                    >
                      <X size={16} />
                    </button>
                  )}
                </div>

                {/* Compact Source Filters */}
                <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
                  {[
                    { id: 'all', label: 'All' },
                    { id: 'network', label: 'From/To PC' },
                    { id: 'pianosoft', label: 'PianoSoft' },
                    { id: 'user', label: 'User' },
                    { id: 'audio', label: 'Audio' },
                  ].map((s) => (
                    <button
                      key={s.id}
                      type="button"
                      onClick={() => setSearchSource(s.id)}
                      className={`px-3 py-1 rounded-full text-xs font-semibold shrink-0 transition-colors ${
                        searchSource === s.id ? 'bg-emerald-500 text-zinc-950' : 'bg-[#242424] text-zinc-300'
                      }`}
                    >
                      {s.label}
                    </button>
                  ))}
                </div>

                {!searchQuery.trim() ? (
                  <div className="space-y-5">
                    <div className="flex flex-wrap gap-1.5">
                      {quickSearchChips.map((chip) => (
                        <button
                          key={chip}
                          type="button"
                          onClick={() => setSearchQuery(chip)}
                          className="px-3 py-1 rounded-full bg-[#242424] hover:bg-[#303030] text-xs font-medium text-zinc-200"
                        >
                          {chip}
                        </button>
                      ))}
                    </div>

                    <div>
                      <h2 className="text-[15px] font-bold text-white mb-2.5">Browse Genres</h2>
                      <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-2">
                        {(homeData?.genres || []).map((g) => (
                          <button
                            key={g.id}
                            type="button"
                            onClick={() => navigate({ view: 'genre', genreId: g.id })}
                            style={{ background: `linear-gradient(135deg, ${g.color} 0%, #18181b 125%)` }}
                            className="h-16 rounded-lg px-3 py-2 text-left flex flex-col justify-between"
                          >
                            <div className="font-bold text-[13px] text-white truncate">{g.name}</div>
                            <div className="text-[11px] text-white/75">{(g.song_count || 0).toLocaleString()} songs</div>
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                ) : searching && !searchResults ? (
                  <div className="py-12 text-center text-zinc-400 text-xs">Searching...</div>
                ) : searchResults ? (
                  <div className="space-y-5">
                    {/* Compact Top Result */}
                    {searchResults.top_result && (
                      <div
                        onClick={() => {
                          const tr = searchResults.top_result!
                          if (tr.type === 'artist') openArtist(tr.item.artist)
                          else if (tr.type === 'song') handlePlaySingle(tr.item)
                          else if (tr.type === 'album') openAlbum(tr.item.source, tr.item.album_id)
                          else if (tr.type === 'playlist') {
                            if (tr.item.kind === 'custom') navigate({ view: 'playlist', playlistId: tr.item.id })
                            else openAlbum('playlist', tr.item.album_id)
                          }
                        }}
                        className="flex items-center gap-3 p-3 rounded-xl bg-[#202024] hover:bg-[#28282d] cursor-pointer"
                      >
                        <Artwork
                          seed={
                            searchResults.top_result.item.artist ||
                            searchResults.top_result.item.title ||
                            searchResults.top_result.item.name
                          }
                          src={searchResults.top_result.item.artwork_url}
                          mosaic={searchResults.top_result.item.cover_urls}
                          resolve={
                            searchResults.top_result.type === 'artist'
                              ? { artist: searchResults.top_result.item.artist, kind: 'artist' }
                              : searchResults.top_result.type === 'song'
                                ? {
                                    title: searchResults.top_result.item.title,
                                    artist: searchResults.top_result.item.artist,
                                    song_uid: searchResults.top_result.item.uid,
                                  }
                                : undefined
                          }
                          genre={searchResults.top_result.item.primary_genre}
                          color={searchResults.top_result.item.color}
                          kind={
                            searchResults.top_result.type === 'artist'
                              ? 'artist'
                              : searchResults.top_result.type === 'playlist'
                                ? 'playlist'
                                : 'song'
                          }
                          label={searchResults.top_result.item.artist}
                          size="md"
                          rounded={searchResults.top_result.type === 'artist' ? 'full' : 'md'}
                        />
                        <div className="min-w-0 flex-1">
                          <div className="text-[10px] font-bold uppercase tracking-wider text-emerald-400">
                            Top {searchResults.top_result.type}
                          </div>
                          <div className="text-base font-bold text-white truncate">
                            {searchResults.top_result.item.title ||
                              searchResults.top_result.item.artist ||
                              searchResults.top_result.item.name}
                          </div>
                          {searchResults.top_result.item.artist && searchResults.top_result.type === 'song' && (
                            <div className="text-xs text-zinc-400 truncate">
                              {searchResults.top_result.item.artist}
                            </div>
                          )}
                        </div>
                        <div className="w-9 h-9 rounded-full bg-emerald-500 text-zinc-950 flex items-center justify-center shrink-0">
                          {searchResults.top_result.type === 'song' &&
                          searchResults.top_result.item.uid === currentSongUid &&
                          (playPending ||
                            pianoState.playback_status === 'load' ||
                            pianoState.playback_status === 'loading') ? (
                            <Loader2 size={16} className="animate-spin text-zinc-950" />
                          ) : searchResults.top_result.type === 'song' &&
                            searchResults.top_result.item.uid === currentSongUid &&
                            isPlaying ? (
                            <Pause size={16} className="fill-zinc-950" />
                          ) : (
                            <Play size={16} className="fill-zinc-950 ml-0.5" />
                          )}
                        </div>
                      </div>
                    )}

                    {/* Songs List */}
                    <div>
                      <h2 className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-1.5 px-1">
                        Songs ({searchResults.songs.length})
                      </h2>
                      {searchResults.songs.length > 0 && (
                        <button
                          type="button"
                          onClick={() => setSearchPlaylistSongs(searchResults.songs)}
                          className="mb-2 px-3 py-1.5 rounded-full bg-white/10 hover:bg-white/15 text-xs font-semibold text-white inline-flex items-center gap-1.5"
                        >
                          <Plus size={14} /> Create Playlist from Results
                        </button>
                      )}
                      {searchResults.songs.length === 0 ? (
                        <div className="rounded-xl bg-white/[0.03] p-6 text-center text-xs text-zinc-400">
                          No songs matched. Try a different spelling, or add it from YouTube.
                        </div>
                      ) : (
                        <div className="space-y-0.5">
                          {searchResults.songs.map((song) => (
                            <SongRow
                              key={song.uid}
                              song={song}
                              showAlbum
                              isCurrent={currentSongUid === song.uid}
                              isPlaying={isPlaying}
                              onPlay={handlePlaySingle}
                              onSwipeQueue={(s) => handleAddToQueue(s, false)}
                              onMore={(s) => openMoreSong(s)}
                            />
                          ))}
                        </div>
                      )}
                    </div>

                    {/* Artists Horizontal Strip */}
                    {searchResults.artists.length > 0 && (
                      <section>
                        <h2 className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-2 px-1">
                          Artists
                        </h2>
                        <div className="flex gap-3 overflow-x-auto pb-1">
                          {searchResults.artists.map((a) => (
                            <button
                              key={a.artist}
                              type="button"
                              onClick={() => openArtist(a.artist)}
                              className="w-[76px] shrink-0 flex flex-col items-center text-center"
                            >
                              <Artwork
                                seed={a.artist}
                                src={a.artwork_url}
                                resolve={{ artist: a.artist, kind: 'artist' }}
                                genre={a.primary_genre}
                                kind="artist"
                                label={a.artist}
                                size="lg"
                                rounded="full"
                                className="w-16 h-16 mb-1"
                              />
                              <div className="text-[11px] font-medium text-white truncate w-full">{a.artist}</div>
                            </button>
                          ))}
                        </div>
                      </section>
                    )}

                    {/* Matching Albums & Playlists */}
                    {(searchResults.albums.length > 0 || searchResults.playlists.length > 0) && (
                      <section>
                        <h2 className="text-xs font-bold uppercase tracking-wider text-zinc-400 mb-2 px-1">
                          Albums & Playlists
                        </h2>
                        <div className="flex gap-2.5 overflow-x-auto pb-1">
                          {searchResults.playlists.map((pl: any) => (
                            <button
                              key={`pl-${pl.kind}-${pl.id || pl.album_id}`}
                              type="button"
                              onClick={() =>
                                pl.kind === 'custom'
                                  ? navigate({ view: 'playlist', playlistId: pl.id })
                                  : openAlbum('playlist', pl.album_id)
                              }
                              className="w-[100px] shrink-0 text-left"
                            >
                              <Artwork
                                seed={pl.name || pl.title}
                                mosaic={pl.cover_urls}
                                color={pl.color}
                                genre={pl.primary_genre}
                                kind="playlist"
                                size="lg"
                                rounded="lg"
                                className="w-[100px] h-[100px] mb-1"
                              />
                              <div className="text-[12px] font-semibold text-white truncate">{pl.name || pl.title}</div>
                              <div className="text-[10px] text-zinc-400">Playlist</div>
                            </button>
                          ))}
                          {searchResults.albums.map((alb) => (
                            <button
                              key={alb.uid}
                              type="button"
                              onClick={() => openAlbum(alb.source, alb.album_id)}
                              className="w-[100px] shrink-0 text-left"
                            >
                              <Artwork
                                seed={alb.title}
                                src={alb.artwork_url}
                                genre={alb.primary_genre}
                                kind="album"
                                size="lg"
                                rounded="lg"
                                className="w-[100px] h-[100px] mb-1"
                              />
                              <div className="text-[12px] font-semibold text-white truncate">{alb.title}</div>
                              <div className="text-[10px] text-zinc-400 truncate">{sourceLabel(alb.source)}</div>
                            </button>
                          ))}
                        </div>
                      </section>
                    )}
                  </div>
                ) : null}
              </div>
            )}

            {/* ==================== ARTISTS DIRECTORY ==================== */}
            {route.view === 'artists' && (
              <div className="space-y-4">
                <div className="flex items-center justify-between gap-2">
                  <h1 className="text-xl sm:text-2xl font-extrabold text-white">Artists</h1>
                  <input
                    type="text"
                    value={artistFilter}
                    onChange={(e) => setArtistFilter(e.target.value)}
                    placeholder="Filter artists..."
                    className="px-3 py-1.5 rounded-lg bg-[#242424] text-xs text-white placeholder-zinc-500 focus:outline-none w-44 sm:w-56"
                  />
                </div>
                <div className="grid grid-cols-3 sm:grid-cols-5 md:grid-cols-6 lg:grid-cols-8 gap-3">
                  {artistsList.map((a) => (
                    <button
                      key={a.artist}
                      type="button"
                      onClick={() => openArtist(a.artist)}
                      className="flex flex-col items-center text-center group"
                    >
                      <Artwork
                        seed={a.artist}
                        src={a.artwork_url}
                        resolve={{ artist: a.artist, kind: 'artist' }}
                        genre={a.primary_genre}
                        kind="artist"
                        label={a.artist}
                        size="lg"
                        rounded="full"
                        className="w-[74px] h-[74px] mb-1.5 group-hover:scale-105 transition-transform"
                      />
                      <div className="text-[12px] font-semibold text-white truncate w-full">{a.artist}</div>
                      <div className="text-[10px] text-zinc-400">{a.song_count} songs</div>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* ==================== ARTIST DETAIL (Compact Edge-to-Edge Spotify Header!) ==================== */}
            {route.view === 'artist' && (
              <div>
                {!artistDetail ? (
                  <div className="py-12 text-center text-zinc-400 text-xs">Loading artist...</div>
                ) : (
                  <>
                    <div
                      className="-mx-3 sm:-mx-6 px-3 sm:px-6 pt-2 pb-4"
                      style={{
                        background: `linear-gradient(180deg, ${(GENRE_COLORS[artistDetail.primary_genre]?.[0] || '#10b981')}66 0%, #121212 100%)`,
                      }}
                    >
                      <button
                        type="button"
                        onClick={goBack}
                        className="inline-flex items-center gap-0.5 -ml-1.5 px-1.5 py-1 rounded-full text-zinc-200 hover:bg-white/10 text-sm font-medium mb-2.5"
                      >
                        <ChevronLeft size={20} /> Back
                      </button>

                      <div className="flex items-center gap-3.5">
                        <Artwork
                          seed={artistDetail.artist}
                          src={artistDetail.artwork_url}
                          resolve={{ artist: artistDetail.artist, kind: 'artist' }}
                          genre={artistDetail.primary_genre}
                          kind="artist"
                          label={artistDetail.artist}
                          size="lg"
                          rounded="full"
                        />
                        <div className="min-w-0 flex-1">
                          <h1 className="text-2xl sm:text-4xl font-extrabold tracking-tight text-white leading-tight truncate">
                            {artistDetail.artist}
                          </h1>
                          <div className="text-xs text-zinc-300/80 mt-0.5">
                            {artistDetail.song_count} songs • {artistDetail.album_count} albums
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() =>
                              api.playContext({ context_type: 'artist', artist: artistDetail.artist, shuffle: true })
                            }
                            className="p-2 rounded-full text-zinc-300 hover:text-white"
                            title="Shuffle"
                          >
                            <Shuffle size={19} />
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              api.playContext({ context_type: 'artist', artist: artistDetail.artist, shuffle: false })
                            }
                            className="w-11 h-11 rounded-full bg-emerald-500 hover:bg-emerald-400 text-zinc-950 flex items-center justify-center shadow-lg active:scale-95 transition-transform"
                            title="Play all"
                          >
                            <Play size={20} className="fill-zinc-950 ml-0.5" />
                          </button>
                        </div>
                      </div>
                    </div>

                    <div className="space-y-0.5 mt-1">
                      {artistDetail.songs.map((song, idx) => (
                        <SongRow
                          key={song.uid}
                          song={song}
                          index={idx}
                          showArtwork
                          showAlbum
                          isCurrent={currentSongUid === song.uid}
                          isPlaying={isPlaying}
                          onPlay={(s) =>
                            handlePlayContext(
                              {
                                context_type: 'artist',
                                artist: artistDetail.artist,
                                start_song_uid: s.uid,
                              },
                              s
                            )
                          }
                          onSwipeQueue={(s) => handleAddToQueue(s, false)}
                          onMore={(s) => openMoreSong(s)}
                        />
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            {/* ==================== GENRE DETAIL ==================== */}
            {route.view === 'genre' && (
              <div>
                {!genreDetail ? (
                  <div className="py-12 text-center text-zinc-400 text-xs">Loading genre...</div>
                ) : (
                  <>
                    <div
                      className="-mx-3 sm:-mx-6 px-3 sm:px-6 pt-2 pb-4"
                      style={{
                        background: `linear-gradient(180deg, ${genreDetail.genre.color}99 0%, #121212 100%)`,
                      }}
                    >
                      <button
                        type="button"
                        onClick={goBack}
                        className="inline-flex items-center gap-0.5 -ml-1.5 px-1.5 py-1 rounded-full text-zinc-200 hover:bg-white/10 text-sm font-medium mb-2"
                      >
                        <ChevronLeft size={20} /> Back
                      </button>
                      <div className="flex items-end justify-between gap-3">
                        <div className="min-w-0">
                          <h1 className="text-2xl sm:text-4xl font-extrabold text-white truncate">
                            {genreDetail.genre.name}
                          </h1>
                          <div className="text-xs text-white/75 mt-0.5">
                            {genreDetail.total.toLocaleString()} songs
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <button
                            type="button"
                            onClick={() => {
                              api.playContext({
                                context_type: 'genre',
                                genre_id: genreDetail.genre.id,
                                sort: genreSort,
                                source: genreSource,
                                shuffle: true,
                              })
                              notify(`Shuffling ${genreDetail.genre.name}`)
                            }}
                            className="p-2 rounded-full text-white/85 hover:text-white"
                            title="Shuffle"
                          >
                            <Shuffle size={20} />
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              api.playContext({
                                context_type: 'genre',
                                genre_id: genreDetail.genre.id,
                                sort: genreSort,
                                source: genreSource,
                                shuffle: false,
                              })
                            }
                            className="w-11 h-11 rounded-full bg-emerald-500 text-zinc-950 flex items-center justify-center shadow-lg"
                            title="Play"
                          >
                            <Play size={20} className="fill-zinc-950 ml-0.5" />
                          </button>
                        </div>
                      </div>

                      {/* Sort & Added-Songs Filter Pills */}
                      <div className="flex flex-wrap items-center gap-1.5 mt-3.5">
                        {[
                          { id: 'popular' as const, label: 'Most Played' },
                          { id: 'recent' as const, label: 'Date Added' },
                          { id: 'title' as const, label: 'A-Z' },
                        ].map((opt) => (
                          <button
                            key={opt.id}
                            type="button"
                            onClick={() => setGenreSort(opt.id)}
                            className={`px-3 py-1.5 rounded-full text-xs font-semibold transition-colors inline-flex items-center gap-1.5 ${
                              genreSort === opt.id
                                ? 'bg-white text-zinc-950 shadow-sm'
                                : 'bg-black/30 hover:bg-black/45 text-white/85 border border-white/10'
                            }`}
                          >
                            {opt.id === 'recent' && <Clock size={12} />}
                            {opt.label}
                          </button>
                        ))}
                        {(genreDetail.added_count ?? 0) > 0 && (
                          <button
                            type="button"
                            onClick={() => {
                              const next = genreSource === 'network' ? 'all' : 'network'
                              setGenreSource(next)
                              if (next === 'network') setGenreSort('recent')
                            }}
                            className={`px-3 py-1.5 rounded-full text-xs font-semibold transition-colors inline-flex items-center gap-1.5 ml-auto sm:ml-2 ${
                              genreSource === 'network'
                                ? 'bg-emerald-500 text-zinc-950 shadow-sm'
                                : 'bg-black/30 hover:bg-black/45 text-emerald-300 border border-emerald-400/30'
                            }`}
                          >
                            <Sparkles size={12} />
                            <span>My Added ({genreDetail.added_count})</span>
                          </button>
                        )}
                      </div>
                    </div>

                    <div className="space-y-0.5 mt-1">
                      {genreDetail.songs.map((song, idx) => (
                        <SongRow
                          key={song.uid}
                          song={song}
                          index={idx}
                          showArtwork
                          isCurrent={currentSongUid === song.uid}
                          isPlaying={isPlaying}
                          onPlay={(s) =>
                            handlePlayContext(
                              {
                                context_type: 'genre',
                                genre_id: genreDetail.genre.id,
                                sort: genreSort,
                                source: genreSource,
                                start_song_uid: s.uid,
                              },
                              s
                            )
                          }
                          onSwipeQueue={(s) => handleAddToQueue(s, false)}
                          onMore={(s) => openMoreSong(s)}
                        />
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            {/* ==================== ALBUMS BROWSER ==================== */}
            {route.view === 'albums' && (
              <div className="space-y-3.5">
                <div className="flex items-center justify-between gap-2">
                  <h1 className="text-xl sm:text-2xl font-extrabold text-white">Albums</h1>
                  <div className="flex items-center gap-1.5">
                    <input
                      type="text"
                      value={albumsFilter}
                      onChange={(e) => setAlbumsFilter(e.target.value)}
                      placeholder="Filter..."
                      className="px-3 py-1.5 rounded-lg bg-[#242424] text-xs text-white placeholder-zinc-500 focus:outline-none w-32 sm:w-48"
                    />
                    <select
                      value={albumsSort}
                      onChange={(e) => setAlbumsSort(e.target.value)}
                      className="px-2.5 py-1.5 rounded-lg bg-[#242424] text-xs font-semibold text-zinc-200 focus:outline-none"
                    >
                      <option value="title">A-Z</option>
                      <option value="most_played">Most Played</option>
                      <option value="songs">Most Songs</option>
                    </select>
                  </div>
                </div>

                <div className="flex gap-1.5 overflow-x-auto pb-0.5">
                  {[
                    { id: 'all', label: 'All' },
                    { id: 'network', label: 'From/To PC' },
                    { id: 'pianosoft', label: 'PianoSoft' },
                    { id: 'user', label: 'User' },
                    { id: 'audio', label: 'Audio' },
                    { id: 'demo', label: 'Demo' },
                  ].map((src) => (
                    <button
                      key={src.id}
                      type="button"
                      onClick={() => {
                        setAlbumsSource(src.id)
                        setRoute({ view: 'albums', source: src.id })
                      }}
                      className={`px-3 py-1 rounded-full text-xs font-semibold shrink-0 ${
                        (route.source || albumsSource) === src.id
                          ? 'bg-emerald-500 text-zinc-950'
                          : 'bg-[#242424] text-zinc-300'
                      }`}
                    >
                      {src.label}
                    </button>
                  ))}
                </div>

                <button
                  type="button"
                  onClick={() => api.playContext({ context_type: 'source', source: route.source || albumsSource, shuffle: true })
                    .catch((err) => notify(err.message || 'Could not shuffle this source'))}
                  className="inline-flex items-center gap-1.5 rounded-full bg-white/10 hover:bg-white/15 px-3 py-1.5 text-xs font-semibold text-white"
                >
                  <Shuffle size={14} /> Shuffle {route.source && route.source !== 'all' ? sourceLabel(route.source) : 'All Albums'}
                </button>

                <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 lg:grid-cols-7 gap-2.5">
                  {filteredAlbums
                    .filter((a) => a.source !== 'playlist')
                    .map((alb) => (
                      <button
                        key={alb.uid}
                        type="button"
                        onClick={() => openAlbum(alb.source, alb.album_id)}
                        className="text-left group"
                      >
                        <Artwork
                          seed={alb.title}
                          src={alb.artwork_url}
                          genre={alb.primary_genre}
                          kind={alb.source === 'network' ? 'network' : 'album'}
                          size="lg"
                          rounded="lg"
                          className="w-full aspect-square h-auto mb-1.5"
                        />
                        <div className="font-semibold text-[12px] text-white truncate">{alb.title}</div>
                        <div className="text-[10px] text-zinc-400 truncate">
                          {alb.primary_artist || sourceLabel(alb.source)}
                        </div>
                      </button>
                    ))}
                </div>
              </div>
            )}

            {/* ==================== ALBUM / NATIVE PLAYLIST DETAIL ==================== */}
            {route.view === 'album' && (
              <div>
                {!albumDetail ? (
                  <div className="py-12 text-center text-zinc-400 text-xs">Loading tracks...</div>
                ) : (
                  <>
                    <div
                      className="-mx-3 sm:-mx-6 px-3 sm:px-6 pt-2 pb-4"
                      style={{
                        background: `linear-gradient(180deg, ${(GENRE_COLORS[albumDetail.album.primary_genre]?.[0] || '#334155')}77 0%, #121212 100%)`,
                      }}
                    >
                      <button
                        type="button"
                        onClick={goBack}
                        className="inline-flex items-center gap-0.5 -ml-1.5 px-1.5 py-1 rounded-full text-zinc-200 hover:bg-white/10 text-sm font-medium mb-2.5"
                      >
                        <ChevronLeft size={20} /> Back
                      </button>

                      <div className="flex items-center gap-3.5">
                        <Artwork
                          seed={albumDetail.album.title}
                          src={albumDetail.album.artwork_url}
                          genre={albumDetail.album.primary_genre}
                          kind={albumDetail.album.source === 'playlist' ? 'playlist' : 'album'}
                          size="lg"
                          rounded="lg"
                        />
                        <div className="min-w-0 flex-1">
                          <h1 className="text-xl sm:text-3xl font-extrabold text-white leading-tight line-clamp-2">
                            {albumDetail.album.title}
                          </h1>
                          <div className="text-xs text-zinc-300/80 mt-1">
                            {albumDetail.album.primary_artist ? `${albumDetail.album.primary_artist} • ` : ''}
                            {sourceLabel(albumDetail.album.source)} • {albumDetail.songs.length} songs
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center justify-between mt-3.5">
                        <div>
                          {albumDetail.album.source === 'playlist' && (
                            <button
                              type="button"
                              onClick={async () => {
                                const pl = await api.cloneNativePlaylist(albumDetail.album.album_id)
                                await refreshHomeAndPlaylists()
                                notify(`Copied "${pl.name}" to Your Playlists`)
                                navigate({ view: 'playlist', playlistId: pl.id })
                              }}
                              className="px-3 py-1.5 rounded-full bg-white/10 hover:bg-white/15 text-zinc-200 font-semibold text-xs flex items-center gap-1.5"
                            >
                              <Copy size={13} /> Editable Copy
                            </button>
                          )}
                        </div>
                        <div className="flex items-center gap-2.5">
                          <button
                            type="button"
                            onClick={() =>
                              api.playContext({
                                context_type: 'album',
                                source: albumDetail.album.source,
                                album_id: albumDetail.album.album_id,
                                shuffle: true,
                              })
                            }
                            className="p-2 rounded-full text-zinc-300 hover:text-white"
                          >
                            <Shuffle size={20} />
                          </button>
                          <button
                            type="button"
                            onClick={() =>
                              api.playContext({
                                context_type: 'album',
                                source: albumDetail.album.source,
                                album_id: albumDetail.album.album_id,
                                shuffle: false,
                              })
                            }
                            className="w-11 h-11 rounded-full bg-emerald-500 text-zinc-950 flex items-center justify-center shadow-lg"
                          >
                            <Play size={20} className="fill-zinc-950 ml-0.5" />
                          </button>
                        </div>
                      </div>
                    </div>

                    <div className="space-y-0.5 mt-1">
                      {albumDetail.songs.map((song, idx) => (
                        <SongRow
                          key={song.uid}
                          song={song}
                          index={idx}
                          showArtwork={albumDetail.album.source === 'playlist' || albumDetail.album.source === 'network'}
                          isCurrent={currentSongUid === song.uid}
                          isPlaying={isPlaying}
                          onPlay={(s) =>
                            handlePlayContext(
                              {
                                context_type: 'album',
                                source: albumDetail.album.source,
                                album_id: albumDetail.album.album_id,
                                start_song_uid: s.uid,
                              },
                              s
                            )
                          }
                          onSwipeQueue={(s) => handleAddToQueue(s, false)}
                          onMore={(s) => openMoreSong(s)}
                        />
                      ))}
                    </div>
                  </>
                )}
              </div>
            )}

            {/* ==================== PLAYLISTS HUB ==================== */}
            {route.view === 'playlists' && (
              <div className="space-y-6">
                <section className="space-y-3">
                  <div className="flex items-center justify-between">
                    <h1 className="text-xl sm:text-2xl font-extrabold text-white">Your Playlists</h1>
                    <button
                      type="button"
                      onClick={() => setShowCreatePlaylist(true)}
                      className="px-3.5 py-1.5 rounded-full bg-emerald-500 text-zinc-950 font-bold text-xs flex items-center gap-1"
                    >
                      <Plus size={15} /> New
                    </button>
                  </div>

                  {/* Clean Spotify-style compact list for custom playlists */}
                  <div className="space-y-1">
                    <div
                      onClick={() => navigate({ view: 'favorites' })}
                      className="flex items-center gap-3 px-2 py-1.5 rounded-lg hover:bg-white/[0.06] cursor-pointer"
                    >
                      <Artwork seed="liked" kind="favorites" size="md" rounded="md" />
                      <div className="min-w-0 flex-1">
                        <div className="text-[14px] font-semibold text-white">Liked Songs</div>
                        <div className="text-xs text-zinc-400">Playlist • {stats.favorites_count} songs</div>
                      </div>
                    </div>

                    {customPlaylists.map((pl) => (
                      <div
                        key={pl.id}
                        onClick={() => navigate({ view: 'playlist', playlistId: pl.id })}
                        className="flex items-center gap-3 px-2 py-1.5 rounded-lg hover:bg-white/[0.06] cursor-pointer"
                      >
                        <Artwork
                          seed={pl.name}
                          mosaic={pl.cover_urls}
                          color={pl.color}
                          kind="playlist"
                          size="md"
                          rounded="md"
                        />
                        <div className="min-w-0 flex-1">
                          <div className="text-[14px] font-semibold text-white truncate">{pl.name}</div>
                          <div className="text-xs text-zinc-400 truncate">
                            {pl.song_count} songs {pl.description ? `• ${pl.description}` : ''}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </section>

                <section className="space-y-3 pt-4 border-t border-white/8">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-base font-bold text-white">
                      Piano Playlists ({nativePlaylists.length})
                    </h2>
                    <input
                      type="text"
                      value={playlistFilter}
                      onChange={(e) => setPlaylistFilter(e.target.value)}
                      placeholder="Filter..."
                      className="px-3 py-1.5 rounded-lg bg-[#242424] text-xs text-white placeholder-zinc-500 focus:outline-none w-40"
                    />
                  </div>
                  <div className="grid grid-cols-3 sm:grid-cols-4 md:grid-cols-6 gap-2.5">
                    {filteredNativePlaylists.map((pl) => (
                      <button
                        key={pl.uid}
                        type="button"
                        onClick={() => openAlbum('playlist', pl.album_id)}
                        className="text-left"
                      >
                        <Artwork
                          seed={pl.title}
                          src={pl.artwork_url}
                          genre={pl.primary_genre}
                          kind="playlist"
                          size="lg"
                          rounded="lg"
                          className="w-full aspect-square h-auto mb-1"
                        />
                        <div className="text-[12px] font-semibold text-white truncate">{pl.title}</div>
                        <div className="text-[10px] text-zinc-400">{pl.song_count} songs</div>
                      </button>
                    ))}
                  </div>
                </section>
              </div>
            )}

            {/* ==================== CUSTOM PLAYLIST DETAIL ==================== */}
            {route.view === 'playlist' && (
              <PlaylistDetailView
                playlistId={route.playlistId}
                currentSongUid={currentSongUid}
                isPlaying={isPlaying}
                onBack={() => navigate({ view: 'playlists' })}
                onDeleted={() => navigate({ view: 'playlists' })}
                onChanged={refreshHomeAndPlaylists}
                onPlayContext={handlePlayContext}
                onSwipeQueue={(s) => handleAddToQueue(s, false)}
                onMoreSong={openMoreSong}
                onNotify={notify}
              />
            )}

            {/* ==================== LIKED SONGS ==================== */}
            {route.view === 'favorites' && (
              <div>
                <div
                  className="-mx-3 sm:-mx-6 px-3 sm:px-6 pt-2 pb-4"
                  style={{ background: 'linear-gradient(180deg, #4f46e599 0%, #121212 100%)' }}
                >
                  <button
                    type="button"
                    onClick={goBack}
                    className="inline-flex items-center gap-0.5 -ml-1.5 px-1.5 py-1 rounded-full text-zinc-200 hover:bg-white/10 text-sm font-medium mb-2"
                  >
                    <ChevronLeft size={20} /> Back
                  </button>
                  <div className="flex items-end justify-between gap-3">
                    <div>
                      <h1 className="text-2xl sm:text-4xl font-extrabold text-white">Liked Songs</h1>
                      <div className="text-xs text-white/75 mt-0.5">{favorites.length} songs</div>
                    </div>
                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={favorites.length === 0}
                        onClick={() => api.playContext({ context_type: 'favorites', shuffle: true })}
                        className="p-2 rounded-full text-white/85 disabled:opacity-40"
                      >
                        <Shuffle size={20} />
                      </button>
                      <button
                        type="button"
                        disabled={favorites.length === 0}
                        onClick={() => api.playContext({ context_type: 'favorites', shuffle: false })}
                        className="w-11 h-11 rounded-full bg-emerald-500 disabled:opacity-40 text-zinc-950 flex items-center justify-center shadow-lg"
                      >
                        <Play size={20} className="fill-zinc-950 ml-0.5" />
                      </button>
                    </div>
                  </div>
                </div>

                {favorites.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-white/12 p-8 text-center text-xs text-zinc-400 mt-3">
                    Tap the "..." menu on any song and choose Save to Liked Songs.
                  </div>
                ) : (
                  <div className="space-y-0.5 mt-1">
                    {favorites.map((song, idx) => (
                      <SongRow
                        key={song.uid}
                        song={song}
                        index={idx}
                        showArtwork
                        isCurrent={currentSongUid === song.uid}
                        isPlaying={isPlaying}
                        onPlay={(s) =>
                          handlePlayContext({ context_type: 'favorites', start_song_uid: s.uid }, s)
                        }
                        onSwipeQueue={(s) => handleAddToQueue(s, false)}
                        onMore={(s) => openMoreSong(s)}
                      />
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* ==================== UP NEXT QUEUE ==================== */}
            {route.view === 'queue' && (
              <div className="space-y-4 max-w-3xl">
                <div className="flex items-center justify-between">
                  <div>
                    <h1 className="text-xl font-extrabold text-white">Play Queue</h1>
                    <p className="text-xs text-zinc-400">
                      {queue.context_name ? `From ${queue.context_name}` : 'Up Next on your piano'}
                    </p>
                  </div>
                  {queue.up_next.length > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        api.clearQueue()
                        notify('Cleared Up Next')
                      }}
                      className="px-3 py-1.5 rounded-full bg-white/10 text-xs font-semibold text-zinc-200"
                    >
                      Clear
                    </button>
                  )}
                </div>

                {queue.current && (
                  <section>
                    <h2 className="text-[11px] font-bold uppercase tracking-wider text-emerald-400 mb-1">
                      Now Playing
                    </h2>
                    <SongRow
                      song={queue.current}
                      isCurrent
                      isPlaying={isPlaying}
                      onPlay={() => api.play()}
                      onMore={(s) => openMoreSong(s)}
                    />
                  </section>
                )}

                <section>
                  <h2 className="text-[11px] font-bold uppercase tracking-wider text-zinc-500 mb-1">
                    Next Up ({queue.up_next.length})
                  </h2>
                  {queue.up_next.length === 0 ? (
                    <div className="rounded-xl border border-dashed border-white/12 p-6 text-center text-xs text-zinc-500">
                      Queue is empty.
                    </div>
                  ) : (
                    <div className="space-y-0.5">
                      {queue.up_next.map((song) => (
                        <div
                          key={song.queue_id}
                          onClick={() => song.queue_id && api.jumpQueue(song.queue_id)}
                          className="flex items-center gap-2.5 px-2 py-1.5 rounded-lg hover:bg-white/[0.06] cursor-pointer"
                        >
                          <Artwork
                            seed={song.album_title || song.title}
                            src={song.artwork_url}
                            genre={song.primary_genre}
                            size="xs"
                            rounded="sm"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="text-[14px] font-medium text-white truncate">{song.title}</div>
                            <div className="text-[12px] text-zinc-400 truncate">{song.artist || song.album_title}</div>
                          </div>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              if (song.queue_id) api.removeFromQueue(song.queue_id)
                            }}
                            className="p-1.5 rounded-full text-zinc-500 hover:text-rose-400"
                          >
                            <Trash2 size={15} />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              </div>
            )}

            {/* ==================== ADD MUSIC (UPLOAD / PATH / YOUTUBE) ==================== */}
            {route.view === 'youtube' && (
              <AddMusicView
                playlists={customPlaylists}
                jobs={ytJobs}
                installState={ytInstallState}
                pianoPlaying={isPlaying}
                currentSongUid={currentSongUid}
                onJobsLoaded={setYtJobs}
                onInstallStateChanged={setYtInstallState}
                onOpenProcessing={() => navigate({ view: 'processing' })}
                onPlaySongUid={(uid) => handlePlaySongByUid(uid, 'your new song')}
                onNotify={notify}
                onLibraryChanged={refreshHomeAndPlaylists}
              />
            )}

            {/* ==================== DEDICATED PROCESSING QUEUE & HISTORY ==================== */}
            {route.view === 'processing' && (
              <ProcessingQueueView
                jobs={ytJobs}
                installState={ytInstallState}
                currentSongUid={currentSongUid}
                isPlaying={isPlaying}
                onJobsChanged={setYtJobs}
                onInstallStateChanged={setYtInstallState}
                onPlaySongUid={(uid) => handlePlaySongByUid(uid, 'your transcribed song')}
                onAddToQueueUid={async (uid) => {
                  await api.addToQueue(uid, false)
                  notify('Added to Up Next queue')
                }}
                onLibraryChanged={refreshHomeAndPlaylists}
                onNotify={notify}
              />
            )}

            {/* ==================== PIANO STUDIO / CONTROLS ==================== */}
            {route.view === 'controls' && (
              <ControlsPanel
                state={pianoState}
                sync={sync}
                stats={stats}
                network={network}
                onNotify={notify}
              />
            )}
          </div>
        </main>
      </div>

      {/* Persistent Now Playing Bar */}
      <NowPlayingBar
        state={pianoState}
        queue={queue}
        loading={playPending}
        optimisticSong={optimisticSong}
        browsing={isBrowsingQueue}
        onCommitBrowsing={commitPendingSkipNow}
        onNext={handleNextTrack}
        onPrev={handlePrevTrack}
        onOpenControls={() => navigate({ view: 'controls' })}
        onOpenQueue={() => navigate({ view: 'queue' })}
        onToggleFavorite={handleToggleFavorite}
        onAddToPlaylist={setPlaylistModalSong}
        onMoreSong={(s) => openMoreSong(s)}
        onOpenArtist={openArtist}
        onOpenAlbum={openAlbum}
        onNotify={notify}
      />

      {/* Tight Native-Feeling Mobile Bottom Tab Bar (stacked below mini player, never overlapped!) */}
      <nav className="md:hidden shrink-0 z-30 bg-[#0b0b0d]/98 backdrop-blur-xl border-t border-white/8 pb-safe">
        <div className="grid grid-cols-5 h-[54px]">
          {[
            { id: 'home', label: 'Home', icon: Home, go: () => navigate({ view: 'home' }) },
            { id: 'search', label: 'Search', icon: Search, go: () => navigate({ view: 'search' }) },
            { id: 'playlists', label: 'Library', icon: ListMusic, go: () => navigate({ view: 'playlists' }) },
            { id: 'youtube', label: 'Add', icon: Plus, go: () => navigate({ view: 'youtube' }) },
            { id: 'controls', label: 'Piano', icon: SlidersHorizontal, go: () => navigate({ view: 'controls' }) },
          ].map((tab) => {
            const Icon = tab.icon
            const active =
              route.view === tab.id ||
              (tab.id === 'playlists' &&
                (route.view === 'playlist' || route.view === 'favorites' || route.view === 'albums' || route.view === 'artists'))
            return (
              <button
                key={tab.id}
                type="button"
                onClick={tab.go}
                className={`flex flex-col items-center justify-center gap-0.5 text-[10px] font-medium ${
                  active ? 'text-white' : 'text-zinc-500'
                }`}
              >
                <Icon size={19} className={active ? 'text-white' : 'text-zinc-500'} />
                <span>{tab.label}</span>
              </button>
            )
          })}
        </div>
      </nav>

      {/* Spotify-style Bottom Action Sheet when tapping "..." on any song */}
      <SongActionSheet
        song={actionSheetState?.song || null}
        onClose={() => setActionSheetState(null)}
        onPlay={handlePlaySingle}
        onPlayNext={(s) => handleAddToQueue(s, true)}
        onAddToQueue={(s) => handleAddToQueue(s, false)}
        onToggleFavorite={handleToggleFavorite}
        onAddToPlaylist={(s) => setPlaylistModalSong(s)}
        onOpenArtist={openArtist}
        onOpenAlbum={openAlbum}
        onMoveUp={actionSheetState?.playlistActions?.onMoveUp}
        onMoveDown={actionSheetState?.playlistActions?.onMoveDown}
        onRemoveFromPlaylist={actionSheetState?.playlistActions?.onRemove}
        onDeleteSong={(s) => setDeleteConfirmSong(s)}
      />

      {/* Stern Permanent Delete Confirmation Modal */}
      {deleteConfirmSong && (
        <div
          className="fixed inset-0 z-[60] bg-black/80 backdrop-blur-xs flex items-center justify-center p-4 animate-sheet-fade"
          onClick={() => !deletingSong && setDeleteConfirmSong(null)}
        >
          <div
            className="w-full max-w-md bg-[#18181b] border border-rose-500/45 rounded-2xl p-5 space-y-4 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start gap-3">
              <div className="w-11 h-11 rounded-full bg-rose-500/20 border border-rose-500/40 text-rose-400 flex items-center justify-center shrink-0">
                <AlertTriangle size={22} />
              </div>
              <div className="min-w-0 flex-1">
                <h3 className="text-base font-extrabold text-white">
                  {deleteConfirmSong.source === 'network'
                    ? 'Permanently Delete Song from Piano?'
                    : 'Permanently Remove Song from Library?'}
                </h3>
                <p className="text-xs text-rose-300 font-semibold mt-0.5">
                  This action cannot be undone.
                </p>
              </div>
            </div>

            <div className="flex items-center gap-3 rounded-xl bg-white/[0.04] border border-white/10 p-3">
              <Artwork
                seed={deleteConfirmSong.album_title || deleteConfirmSong.title}
                src={deleteConfirmSong.artwork_url}
                genre={deleteConfirmSong.primary_genre}
                size="sm"
                rounded="md"
              />
              <div className="min-w-0 flex-1">
                <div className="text-sm font-bold text-white truncate">{deleteConfirmSong.title}</div>
                <div className="text-xs text-zinc-400 truncate">
                  {deleteConfirmSong.artist || deleteConfirmSong.album_title}
                </div>
                {deleteConfirmSong.filename && (
                  <div className="text-[11px] font-mono text-zinc-500 truncate mt-0.5">
                    {deleteConfirmSong.filename}
                  </div>
                )}
              </div>
            </div>

            <div className="rounded-xl bg-rose-500/12 border border-rose-500/30 p-3.5 text-xs text-rose-100 leading-relaxed space-y-1.5">
              <p className="font-bold text-rose-300">
                This does NOT just remove the song from your queue or a playlist.
              </p>
              {deleteConfirmSong.source === 'network' ? (
                <p>
                  Confirming will <strong className="text-white">permanently erase the MIDI file off your Disklavier piano</strong>, stop playback if it is playing, and wipe it from your entire library, search, Liked Songs, and every playlist. You would need to re-import or re-transcribe it to get it back.
                </p>
              ) : (
                <p>
                  Confirming will <strong className="text-white">permanently remove this song from your Disklavier Studio library</strong>, search, Liked Songs, and every playlist (built-in read-only Yamaha hardware files cannot be erased over Wi-Fi, so it will remain permanently hidden in the app).
                </p>
              )}
            </div>

            <div className="flex items-center justify-end gap-2 pt-1">
              <button
                type="button"
                disabled={deletingSong}
                onClick={() => setDeleteConfirmSong(null)}
                className="px-4 py-2 rounded-full bg-white/10 hover:bg-white/15 disabled:opacity-50 text-xs font-semibold text-zinc-200"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={deletingSong}
                onClick={handleConfirmDeleteSong}
                className="px-4 py-2 rounded-full bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-xs font-bold text-white flex items-center gap-1.5 shadow-lg shadow-rose-900/40"
              >
                {deletingSong ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                <span>{deletingSong ? 'Deleting...' : 'Yes, Delete Permanently'}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Add to Playlist / Create Playlist Modal */}
      {(playlistModalSong || showCreatePlaylist || searchPlaylistSongs.length > 0) && (
        <AddToPlaylistModal
          song={playlistModalSong}
          playlists={customPlaylists}
          createOnly={!playlistModalSong}
          resultCount={searchPlaylistSongs.length}
          onClose={() => {
            setPlaylistModalSong(null)
            setShowCreatePlaylist(false)
            setSearchPlaylistSongs([])
          }}
          onAddToExisting={async (playlistId, song) => {
            await api.addSongsToPlaylist(playlistId, [song.uid])
            await refreshHomeAndPlaylists()
            const target = customPlaylists.find((p) => p.id === playlistId)
            notify(`Added "${song.title}" to ${target?.name || 'playlist'}`)
          }}
          onCreateAndAdd={async (name, color, song) => {
            const songUids = song ? [song.uid] : searchPlaylistSongs.map((result) => result.uid)
            const pl = await api.createPlaylist(name, '', color, songUids)
            await refreshHomeAndPlaylists()
            notify(`Created "${pl.name}"${songUids.length ? ` with ${songUids.length} ${songUids.length === 1 ? "song" : "songs"}` : ''}`)
            if (!song) navigate({ view: 'playlist', playlistId: pl.id })
          }}
        />
      )}

      {showUpdateModal && updateInfo && (
        <UpdateModal
          info={updateInfo}
          onClose={() => setShowUpdateModal(false)}
          onUpdateChanged={(next) => setUpdateInfo(next)}
          onNotify={notify}
        />
      )}

      {toast && (
        <div className="fixed bottom-[calc(132px+env(safe-area-inset-bottom))] md:bottom-[92px] left-1/2 -translate-x-1/2 z-50 px-4 py-2 rounded-full bg-white text-zinc-950 font-semibold text-xs shadow-2xl flex items-center gap-1.5 max-w-[90vw] truncate animate-toast-pop">
          <Radio size={13} className="shrink-0 text-emerald-600" />
          <span className="truncate">{toast}</span>
        </div>
      )}
    </div>
  )
}
