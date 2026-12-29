import React, { useEffect, useRef, useState } from 'react'
import {
  Upload,
  FolderOpen,
  Youtube,
  Pause,
  Play,
  Loader2,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  FileArchive,
  RefreshCw,
  Activity,
  Download,
} from 'lucide-react'
import type { CustomPlaylist, Song } from '../types'
import { Artwork } from './Artwork'
import type { ToolkitInstallState, YouTubeJob } from './ProcessingQueueView'

interface AddMusicViewProps {
  playlists: CustomPlaylist[]
  jobs: YouTubeJob[]
  installState: ToolkitInstallState | null
  pianoPlaying: boolean
  currentSongUid?: string
  onJobsLoaded: React.Dispatch<React.SetStateAction<YouTubeJob[]>>
  onInstallStateChanged: (state: ToolkitInstallState) => void
  onOpenProcessing: () => void
  onPlaySongUid: (uid: string) => void
  onNotify: (msg: string) => void
  onLibraryChanged: () => void
}

interface UploadResult {
  uploaded_count: number
  folder: string
  indexed: boolean
  mac_only?: boolean
  needs_stop: boolean
  message: string
  songs: Song[]
  audio_jobs?: YouTubeJob[]
  skipped?: string[]
}

const MEDIA_FORMATS = [
  '.aac', '.aif', '.aiff', '.alac', '.flac', '.m4a', '.mp3', '.ogg', '.opus', '.wav', '.wma',
  '.m4v', '.mov', '.mp4', '.webm',
]
const FILE_FORMATS = ['.mid', '.midi', '.zip', ...MEDIA_FORMATS]
const extension = (name: string) => name.slice(name.lastIndexOf('.')).toLowerCase()

function albumFolder(album: string, artist: string, fallback: string) {
  const name = album.trim() || fallback
  const performer = artist.trim()
  if (!performer || name.toLowerCase().endsWith(` - ${performer.toLowerCase()}`)) return name
  return `${name.slice(0, Math.max(1, 61 - performer.length)).trim()} - ${performer}`
}

export const AddMusicView: React.FC<AddMusicViewProps> = ({
  playlists,
  jobs,
  installState,
  pianoPlaying,
  currentSongUid,
  onJobsLoaded,
  onInstallStateChanged,
  onOpenProcessing,
  onPlaySongUid,
  onNotify,
  onLibraryChanged,
}) => {
  const [tab, setTab] = useState<'youtube' | 'upload' | 'path'>('youtube')

  // Upload & Path shared options
  const [existingFolders, setExistingFolders] = useState<string[]>([])
  const [folderName, setFolderName] = useState('Uploaded Songs')
  const [albumArtist, setAlbumArtist] = useState('')
  const [macOnly, setMacOnly] = useState(false)
  const [playlistMode, setPlaylistMode] = useState<'none' | 'existing' | 'new'>('none')
  const [selectedPlaylistId, setSelectedPlaylistId] = useState<string>('')
  const [newPlaylistName, setNewPlaylistName] = useState('')
  const [stopToIndex, setStopToIndex] = useState(false)
  const [pendingRefresh, setPendingRefresh] = useState(false)
  const [pendingCount, setPendingCount] = useState(0)

  // File upload state
  const [selectedFiles, setSelectedFiles] = useState<File[]>([])
  const [dragging, setDragging] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [finishingIndex, setFinishingIndex] = useState(false)
  const [lastResult, setLastResult] = useState<UploadResult | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const folderInputRef = useRef<HTMLInputElement | null>(null)

  // Local path import state
  const [localPath, setLocalPath] = useState('')
  const [importingPath, setImportingPath] = useState(false)

  // YouTube state
  const [ytAvailableLocal, setYtAvailableLocal] = useState(false)
  const ytAvailable = installState ? installState.available : ytAvailableLocal
  const ytInstalling = installState?.status === 'installing'
  const hasMediaFiles = selectedFiles.some((file) => MEDIA_FORMATS.includes(extension(file.name)))
  const [ytUrl, setYtUrl] = useState('')
  const [ytFolderName, setYtFolderName] = useState('')
  const [ytMacOnly, setYtMacOnly] = useState(false)
  const [ytTitle, setYtTitle] = useState('')
  const [ytArtist, setYtArtist] = useState('')
  const [ytComposer, setYtComposer] = useState('')
  const [ytSolo, setYtSolo] = useState(false)
  const [ytExtraPlaylistId, setYtExtraPlaylistId] = useState<string>('')
  const [ytPreviewing, setYtPreviewing] = useState(false)
  const [ytSubmitting, setYtSubmitting] = useState(false)

  const refreshFolders = () => {
    fetch('/api/upload/folders')
      .then((r) => r.json())
      .then((d) => {
        setExistingFolders((d.folders || []).map((f: any) => f.name))
        setPendingRefresh(Boolean(d.pending_refresh))
        setPendingCount(d.pending_count || 0)
      })
      .catch(() => {})
  }

  useEffect(() => {
    refreshFolders()
    fetch('/api/youtube/status')
      .then((r) => r.json())
      .then((d) => {
        setYtAvailableLocal(Boolean(d.available))
        if (d.install) onInstallStateChanged(d.install)
        onJobsLoaded(d.jobs || [])
      })
      .catch(() => {})
  }, [])

  const addPickedFiles = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return
    const files = Array.from(fileList).filter((f) =>
      !f.name.startsWith('.') && !f.webkitRelativePath?.split('/').includes('__MACOSX')
    )
    const valid = files.filter((file) => FILE_FORMATS.includes(extension(file.name)))
    if (valid.length === 0) {
      onNotify('Choose MIDI, a MIDI ZIP, or a supported audio or video file.')
      return
    }
    if (valid.length < files.length) {
      onNotify(`Skipped ${files.length - valid.length} unsupported file(s)`)
    }
    setSelectedFiles((prev) => [...prev, ...valid])
    // If picking a folder, auto-suggest its folder name
    const rel = valid[0].webkitRelativePath
    if (rel?.includes('/')) {
      setFolderName(rel.split('/')[0])
    }
  }

  const showImportResult = (data: UploadResult) => {
    setLastResult(data)
    const queuedJobs = data.audio_jobs || []
    if (queuedJobs.length) {
      onJobsLoaded((current) => {
        const knownIds = new Set(current.map((job) => job.id))
        return [...queuedJobs.filter((job) => !knownIds.has(job.id)).reverse(), ...current]
      })
    }
    refreshFolders()
    onLibraryChanged()
    onNotify(data.message)
  }

  const handleUploadSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (selectedFiles.length === 0 || uploading || (hasMediaFiles && !ytAvailable)) return
    setUploading(true)
    setLastResult(null)
    try {
      const form = new FormData()
      for (const f of selectedFiles) {
        form.append('files', f, f.name)
      }
      form.append('folder_name', albumFolder(folderName, albumArtist, 'Uploaded Songs'))
      form.append('mac_only', String(macOnly && hasMediaFiles))
      if (playlistMode === 'existing' && selectedPlaylistId) {
        form.append('playlist_id', selectedPlaylistId)
      } else if (playlistMode === 'new' && newPlaylistName.trim()) {
        form.append('create_playlist_name', newPlaylistName.trim())
      }
      form.append('stop_to_index', String(stopToIndex))

      const res = await fetch('/api/upload/files', { method: 'POST', body: form })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Upload failed')

      setSelectedFiles([])
      showImportResult(data)
    } catch (err: any) {
      onNotify(err.message || 'Upload error')
    } finally {
      setUploading(false)
    }
  }

  const handlePathImport = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!localPath.trim() || importingPath) return
    setImportingPath(true)
    setLastResult(null)
    try {
      const res = await fetch('/api/upload/from-path', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          path: localPath.trim(),
          folder_name: albumFolder(folderName, albumArtist, 'Uploaded Songs'),
          mac_only: macOnly,
          playlist_id: playlistMode === 'existing' && selectedPlaylistId ? Number(selectedPlaylistId) : null,
          create_playlist_name: playlistMode === 'new' ? newPlaylistName.trim() : '',
          stop_to_index: stopToIndex,
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Import failed')

      setLocalPath('')
      showImportResult(data)
    } catch (err: any) {
      onNotify(err.message || 'Import error')
    } finally {
      setImportingPath(false)
    }
  }

  const handleFinishIndex = async () => {
    setFinishingIndex(true)
    try {
      const res = await fetch('/api/upload/finish-index', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ stop_if_playing: true }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Indexing failed')
      setLastResult((prev) =>
        prev ? { ...prev, ...data } : { uploaded_count: data.songs?.length || 0, folder: folderName, ...data }
      )
      refreshFolders()
      onLibraryChanged()
      onNotify(data.message || 'Piano library updated!')
    } catch (err: any) {
      onNotify(err.message || 'Could not finish indexing')
    } finally {
      setFinishingIndex(false)
    }
  }

  const handleYtPreview = async () => {
    if (!ytUrl.trim()) return
    setYtPreviewing(true)
    try {
      const res = await fetch('/api/youtube/preview', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url: ytUrl.trim() }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Could not read video')
      if (data.title) setYtTitle(data.title)
      if (data.artist) setYtArtist(data.artist)
      if (data.composer) setYtComposer(data.composer)
      onNotify(`Found: ${data.title}`)
    } catch (err: any) {
      onNotify(err.message || 'Could not preview URL')
    } finally {
      setYtPreviewing(false)
    }
  }

  const handleYtSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!ytUrl.trim() || ytSubmitting) return
    setYtSubmitting(true)
    try {
      const res = await fetch('/api/youtube/add', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          url: ytUrl.trim(),
          title: ytTitle.trim(),
          artist: ytArtist.trim(),
          composer: ytComposer.trim(),
          solo: ytSolo,
          folder_name: ytFolderName.trim() ? albumFolder(ytFolderName, ytArtist, 'YouTube Additions') : 'YouTube Additions',
          mac_only: ytMacOnly,
          playlist_id: ytExtraPlaylistId ? Number(ytExtraPlaylistId) : null,
        }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Failed to start transcription')
      if (data.batch && Array.isArray(data.jobs)) {
        const ids = new Set(data.jobs.map((j: YouTubeJob) => j.id))
        onJobsLoaded([...data.jobs.reverse(), ...jobs.filter((j) => !ids.has(j.id))])
        onNotify(`Queued ${data.jobs.length} YouTube videos!`)
      } else {
        onJobsLoaded([data, ...jobs.filter((j) => j.id !== data.id)])
        onNotify('Added to processing queue!')
      }
      setYtUrl('')
      setYtTitle('')
      setYtArtist('')
      setYtComposer('')
      onOpenProcessing()
    } catch (err: any) {
      onNotify(err.message || 'Error starting transcription')
    } finally {
      setYtSubmitting(false)
    }
  }

  const renderDestinationControls = () => (
    <div className="space-y-3 pt-1">
      {/* Piano Album / Folder destination */}
      <div>
        <label className="block text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mb-1">
          Piano Album / Folder
        </label>
        <input
          type="text"
          aria-label="Piano album or folder"
          value={folderName}
          onChange={(e) => setFolderName(e.target.value)}
          placeholder="e.g. Uploaded Songs, Holiday Midis..."
          className="w-full px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400"
        />
        {existingFolders.length > 0 && (
          <div className="flex flex-wrap gap-1.5 mt-1.5">
            {existingFolders.map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => {
                  setFolderName(f)
                  setAlbumArtist('')
                }}
                className={`px-2.5 py-0.5 rounded-full text-[11px] font-medium transition-colors ${
                  folderName === f ? 'bg-emerald-500 text-zinc-950 font-semibold' : 'bg-white/8 text-zinc-300 hover:bg-white/14'
                }`}
              >
                {f}
              </button>
            ))}
          </div>
        )}
      </div>

      <label className="block text-xs text-zinc-300">
        Album artist (optional)
        <input
          type="text"
          value={albumArtist}
          onChange={(e) => setAlbumArtist(e.target.value)}
          placeholder="Adds the artist after the album name"
          className="mt-1 w-full px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white"
        />
      </label>
      {(tab === 'path' || hasMediaFiles) && (
        <label className="flex items-center gap-2 text-xs text-zinc-300">
          <input type="checkbox" checked={macOnly} onChange={(e) => setMacOnly(e.target.checked)} className="accent-emerald-500" />
          Save converted MIDI on this Mac only
        </label>
      )}
      {macOnly && (
        <p className="text-xs text-zinc-400">Find the MIDI in Processing. You can download it or send it to the piano later.</p>
      )}

      {/* Optional auto-add to Playlist */}
      <div>
        <label className="block text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mb-1">
          Also Add to Playlist (optional)
        </label>
        <div className="flex gap-1.5 mb-2">
          {[
            { id: 'none' as const, label: 'None' },
            { id: 'existing' as const, label: 'Existing Playlist' },
            { id: 'new' as const, label: 'New Playlist' },
          ].map((m) => (
            <button
              key={m.id}
              type="button"
              onClick={() => setPlaylistMode(m.id)}
              className={`px-2.5 py-1 rounded-full text-xs font-semibold ${
                playlistMode === m.id ? 'bg-white text-zinc-950' : 'bg-white/8 text-zinc-300'
              }`}
            >
              {m.label}
            </button>
          ))}
        </div>

        {playlistMode === 'existing' && (
          <select
            value={selectedPlaylistId}
            onChange={(e) => setSelectedPlaylistId(e.target.value)}
            className="w-full px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white focus:outline-none"
          >
            <option value="">Choose a playlist...</option>
            {playlists.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.song_count} songs)
              </option>
            ))}
          </select>
        )}

        {playlistMode === 'new' && (
          <input
            type="text"
            value={newPlaylistName}
            onChange={(e) => setNewPlaylistName(e.target.value)}
            placeholder="New playlist name..."
            className="w-full px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400"
          />
        )}
      </div>

      {pianoPlaying && !macOnly && (
        <label className="flex items-start gap-2 text-xs text-zinc-300 cursor-pointer bg-amber-500/10 border border-amber-500/20 rounded-lg p-2.5">
          <input
            type="checkbox"
            checked={stopToIndex}
            onChange={(e) => setStopToIndex(e.target.checked)}
            className="mt-0.5 accent-emerald-500"
          />
          <span>
            <strong className="text-amber-200">Piano is currently playing.</strong> Stop playback to index direct MIDI uploads now. Converted files are indexed when playback stops or between tracks.
          </span>
        </label>
      )}
    </div>
  )

  return (
    <div className="space-y-4 pb-8 max-w-2xl">
      <div>
        <h1 className="text-xl sm:text-2xl font-extrabold text-white">Add Music</h1>
        <p className="text-xs text-zinc-400 mt-0.5">
          Add MIDI directly or transcribe piano from audio, video, or a YouTube link.
        </p>
      </div>

      {/* Pending index banner if songs were uploaded while piano was playing */}
      {pendingRefresh && (
        <div className="rounded-xl bg-amber-500/15 border border-amber-400/30 p-3 flex items-center justify-between gap-3">
          <div className="text-xs text-amber-100">
            <strong>{pendingCount || 'New'} song(s) uploaded to piano</strong> and waiting to be indexed.
          </div>
          <button
            type="button"
            disabled={finishingIndex}
            onClick={handleFinishIndex}
            className="px-3 py-1.5 rounded-full bg-emerald-500 text-zinc-950 font-bold text-xs flex items-center gap-1 shrink-0"
          >
            <RefreshCw size={13} className={finishingIndex ? 'animate-spin' : ''} />
            {finishingIndex ? 'Indexing...' : 'Stop & Index Now'}
          </button>
        </div>
      )}

      {/* Clean 3-tab segmented switcher */}
      <div className="grid grid-cols-3 gap-1 p-1 rounded-xl bg-[#1e1e22] border border-white/8">
        {[
          { id: 'youtube' as const, label: 'YouTube', icon: Youtube },
          { id: 'upload' as const, label: 'Upload Files', icon: Upload },
          { id: 'path' as const, label: 'Mac Folder', icon: FolderOpen },
        ].map((t) => {
          const Icon = t.icon
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`py-2 px-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 transition-colors ${
                tab === t.id ? 'bg-white text-zinc-950 shadow' : 'text-zinc-400 hover:text-white'
              }`}
            >
              <Icon size={14} />
              <span>{t.label}</span>
            </button>
          )
        })}
      </div>

      {/* ==================== TAB 1: UPLOAD FILES / FOLDERS / ZIP ==================== */}
      {tab === 'upload' && (
        <form onSubmit={handleUploadSubmit} className="bg-[#18181b] border border-white/8 rounded-2xl p-4 space-y-4">
          <div
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault()
              setDragging(false)
              addPickedFiles(e.dataTransfer.files)
            }}
            className={`rounded-xl border-2 border-dashed p-5 text-center transition-colors ${
              dragging ? 'border-emerald-400 bg-emerald-500/10' : 'border-white/15 bg-black/25'
            }`}
          >
            <FileArchive size={28} className="mx-auto text-emerald-400 mb-2" />
            <div className="text-sm font-bold text-white">Drop MIDI, audio, or video files here</div>
            <p className="text-xs text-zinc-400 mt-0.5">
              MIDI, MIDI ZIP, MP3, M4A, WAV, FLAC, AAC, AIFF, ALAC, Ogg, Opus, WMA, MP4, M4V, MOV, and WebM
            </p>
            <div className="flex flex-wrap items-center justify-center gap-2 mt-3.5">
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="px-3.5 py-1.5 rounded-full bg-white text-zinc-950 font-bold text-xs"
              >
                Choose Files
              </button>
              <button
                type="button"
                onClick={() => folderInputRef.current?.click()}
                className="px-3.5 py-1.5 rounded-full bg-white/10 hover:bg-white/15 text-white font-semibold text-xs"
              >
                Choose Whole Folder
              </button>
            </div>
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept={FILE_FORMATS.join(',')}
              onChange={(e) => {
                addPickedFiles(e.currentTarget.files)
                e.currentTarget.value = ''
              }}
              className="hidden"
            />
            <input
              ref={folderInputRef}
              type="file"
              multiple
              webkitdirectory=""
              onChange={(e) => {
                addPickedFiles(e.currentTarget.files)
                e.currentTarget.value = ''
              }}
              className="hidden"
            />
          </div>

          <div className="text-xs text-zinc-400">
            Audio and video are transcribed to piano MIDI locally on the host Mac.
            {!ytAvailable && (
              <button type="button" onClick={onOpenProcessing} className="ml-1 font-semibold text-emerald-400">
                {ytInstalling ? 'View engine setup' : 'Set up the transcription engine'}
              </button>
            )}
          </div>

          {selectedFiles.length > 0 && (
            <div className="bg-black/30 rounded-xl p-3 space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-bold text-emerald-400">
                  {selectedFiles.length} file{selectedFiles.length === 1 ? '' : 's'} ready to upload
                </span>
                <button
                  type="button"
                  onClick={() => setSelectedFiles([])}
                  className="text-zinc-400 hover:text-white"
                >
                  Clear
                </button>
              </div>
              <div className="max-h-32 overflow-y-auto space-y-0.5 text-xs text-zinc-300">
                {selectedFiles.slice(0, 30).map((f, i) => (
                  <div key={i} className="truncate">
                    • {f.name}
                  </div>
                ))}
                {selectedFiles.length > 30 && (
                  <div className="text-zinc-500">+ {selectedFiles.length - 30} more...</div>
                )}
              </div>
            </div>
          )}

          {renderDestinationControls()}

          <button
            type="submit"
            disabled={selectedFiles.length === 0 || uploading || (hasMediaFiles && !ytAvailable)}
            className="w-full py-2.5 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-zinc-950 font-bold text-sm flex items-center justify-center gap-2"
          >
            {uploading ? <Loader2 size={16} className="animate-spin" /> : <Upload size={16} />}
            <span>{uploading ? 'Importing…' : hasMediaFiles ? 'Import Files' : 'Upload to Piano'}</span>
          </button>
        </form>
      )}

      {/* ==================== TAB 2: SLURP FROM MAC FOLDER PATH ==================== */}
      {tab === 'path' && (
        <form onSubmit={handlePathImport} className="bg-[#18181b] border border-white/8 rounded-2xl p-4 space-y-4">
          <div>
            <label className="block text-[11px] font-semibold uppercase tracking-wider text-zinc-400 mb-1">
              File or Folder Path on Host Mac
            </label>
            <input
              type="text"
              required
              value={localPath}
              onChange={(e) => setLocalPath(e.target.value)}
              placeholder="~/Downloads/New Piano Midis  or  ~/Desktop/songs.zip"
              className="w-full px-3 py-2.5 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400 font-mono"
            />
            <p className="text-[11px] text-zinc-400 mt-1">
              In Finder, hold Option and right-click a file or folder to copy its pathname. Folders include supported audio, video, and MIDI files in subfolders, plus MIDI files inside ZIPs.
            </p>
          </div>

          {renderDestinationControls()}

          <button
            type="submit"
            disabled={!localPath.trim() || importingPath}
            className="w-full py-2.5 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-zinc-950 font-bold text-sm flex items-center justify-center gap-2"
          >
            {importingPath ? <Loader2 size={16} className="animate-spin" /> : <FolderOpen size={16} />}
            <span>{importingPath ? 'Importing…' : macOnly ? 'Convert and Save on Mac' : 'Import to Piano'}</span>
          </button>
        </form>
      )}

      {/* ==================== TAB 3: YOUTUBE TO PIANO ==================== */}
      {tab === 'youtube' && (
        <div className="space-y-4">
          <form onSubmit={handleYtSubmit} className="bg-[#18181b] border border-white/8 rounded-2xl p-4 space-y-3.5">
            {!ytAvailable && (
              <div className="text-xs text-emerald-100 bg-emerald-500/12 border border-emerald-500/30 rounded-xl p-3.5 flex flex-wrap items-center justify-between gap-3">
                <div className="leading-relaxed max-w-md">
                  <strong className="text-white block mb-0.5">Local Transcription Engine</strong>
                  Install the free open-source piano transcriber directly on this Mac (~2 GB, takes 2-3 minutes once). No API keys or fees.
                </div>
                <button
                  type="button"
                  disabled={ytInstalling}
                  onClick={async () => {
                    try {
                      const r = await fetch('/api/youtube/install', { method: 'POST' })
                      const d = await r.json()
                      if (r.ok) onInstallStateChanged(d)
                      onOpenProcessing()
                    } catch {
                      onOpenProcessing()
                    }
                  }}
                  className="px-3.5 py-2 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-50 text-zinc-950 font-bold text-xs flex items-center gap-1.5 shrink-0"
                >
                  {ytInstalling ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
                  <span>{ytInstalling ? `Installing (${installState?.progress || 0}%)...` : 'Install Transcription Engine'}</span>
                </button>
              </div>
            )}

            <div className="flex items-start gap-2">
              <textarea
                rows={2}
                required
                value={ytUrl}
                onChange={(e) => setYtUrl(e.target.value)}
                placeholder={'Paste one or more YouTube links (one per line)...\nhttps://www.youtube.com/watch?v=...'}
                className="flex-1 px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white placeholder-zinc-500 focus:outline-none focus:border-emerald-400 resize-y"
              />
              <button
                type="button"
                disabled={!ytUrl.trim() || ytPreviewing || !ytAvailable}
                onClick={handleYtPreview}
                className="px-3 py-2 rounded-lg bg-white/10 hover:bg-white/15 disabled:opacity-40 text-xs font-semibold text-white shrink-0"
              >
                {ytPreviewing ? '...' : 'Auto-Fill'}
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input
                type="text"
                value={ytTitle}
                onChange={(e) => setYtTitle(e.target.value)}
                placeholder="Song title (optional)"
                className="px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-xs text-white placeholder-zinc-500"
              />
              <input
                type="text"
                value={ytArtist}
                onChange={(e) => setYtArtist(e.target.value)}
                placeholder="Performer (optional)"
                className="px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-xs text-white placeholder-zinc-500"
              />
              <input
                type="text"
                value={ytComposer}
                onChange={(e) => setYtComposer(e.target.value)}
                placeholder="Composer (optional)"
                className="px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-xs text-white placeholder-zinc-500"
              />
            </div>

            <label className="block text-xs text-zinc-300">
              Piano album or folder (optional)
              <input
                type="text"
                value={ytFolderName}
                onChange={(e) => setYtFolderName(e.target.value)}
                placeholder="YouTube Additions"
                className="mt-1 w-full px-3 py-2 rounded-lg bg-[#1c1c1e] border border-white/10 text-sm text-white"
              />
            </label>
            {ytFolderName.trim() && ytArtist.trim() && (
              <p className="text-xs text-zinc-400">{albumFolder(ytFolderName, ytArtist, 'YouTube Additions')}</p>
            )}
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <input type="checkbox" checked={ytMacOnly} onChange={(e) => setYtMacOnly(e.target.checked)} className="accent-emerald-500" />
              Save converted MIDI on this Mac only
            </label>

            <div className="flex flex-wrap items-center gap-3 text-xs text-zinc-300">
              <label className="inline-flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={ytSolo}
                  onChange={(e) => setYtSolo(e.target.checked)}
                  className="accent-emerald-500"
                />
                <span>Solo piano video (skips stemming, faster)</span>
              </label>

              {playlists.length > 0 && (
                <select
                  value={ytExtraPlaylistId}
                  onChange={(e) => setYtExtraPlaylistId(e.target.value)}
                  className="px-2.5 py-1.5 rounded-lg bg-[#1c1c1e] border border-white/10 text-xs text-zinc-200 focus:outline-none"
                >
                  <option value="">Also add to playlist (optional)...</option>
                  {playlists
                    .filter((p) => p.name.toLowerCase() !== 'added from youtube')
                    .map((p) => (
                      <option key={p.id} value={p.id}>
                        + {p.name}
                      </option>
                    ))}
                </select>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-0.5">
              <span className="text-[11px] text-zinc-400">
                {ytMacOnly
                  ? 'Find the MIDI in Processing after conversion.'
                  : <>Automatically saved to your <strong className="text-emerald-300">Added from YouTube</strong> playlist.</>}
              </span>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={onOpenProcessing}
                  className="px-3 py-2 rounded-full bg-white/10 hover:bg-white/15 text-xs font-semibold text-zinc-200 flex items-center gap-1.5"
                >
                  <Activity size={13} className="text-emerald-400" />
                  <span>Processing Queue ({jobs.length})</span>
                </button>
                <button
                  type="submit"
                  disabled={!ytAvailable || !ytUrl.trim() || ytSubmitting}
                  className="px-4 py-2 rounded-full bg-emerald-500 hover:bg-emerald-400 disabled:opacity-40 text-zinc-950 font-bold text-xs flex items-center gap-1.5"
                >
                  <Sparkles size={14} /> {ytSubmitting ? 'Queueing...' : 'Add to Queue'}
                </button>
              </div>
            </div>
          </form>

          {jobs.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <div className="text-xs font-bold uppercase tracking-wider text-zinc-400">Recent Queue & History</div>
                <button
                  type="button"
                  onClick={onOpenProcessing}
                  className="text-xs font-semibold text-emerald-400 hover:text-emerald-300"
                >
                  Open Full Queue &rarr;
                </button>
              </div>
              {jobs.slice(0, 5).map((job) => (
                <div
                  key={job.id}
                  onClick={onOpenProcessing}
                  className="bg-[#18181b] hover:bg-[#1f1f24] border border-white/8 rounded-xl p-3 space-y-1.5 cursor-pointer transition-colors"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-white truncate">{job.title || job.url}</div>
                      <div className="text-xs text-zinc-400 truncate">{job.message}</div>
                    </div>
                    {job.status === 'done' && job.song_uid ? (
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation()
                          onPlaySongUid(job.song_uid)
                        }}
                        className="px-3 py-1 rounded-full bg-emerald-500 text-zinc-950 font-bold text-xs flex items-center gap-1 shrink-0"
                      >
                        {job.song_uid === currentSongUid && pianoPlaying ? (
                          <>
                            <Pause size={12} className="fill-zinc-950" /> Pause
                          </>
                        ) : (
                          <>
                            <Play size={12} className="fill-zinc-950" /> Play
                          </>
                        )}
                      </button>
                    ) : job.status === 'failed' ? (
                      <AlertCircle size={16} className="text-rose-400 shrink-0" />
                    ) : job.status === 'queued' ? (
                      <span className="text-[11px] font-semibold text-zinc-400 shrink-0">
                        #{job.queue_position || 'Q'} Queued
                      </span>
                    ) : (
                      <span className="text-xs font-semibold text-emerald-400 shrink-0">{job.progress}%</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ==================== UPLOAD RESULT CARD ==================== */}
      {lastResult && (
        <div className="bg-[#18181b] border border-emerald-500/30 rounded-2xl p-4 space-y-3">
          <div className="flex items-start justify-between gap-2">
            <div className="flex items-start gap-2">
              <CheckCircle2 size={18} className="text-emerald-400 shrink-0 mt-0.5" />
              <div>
                <div className="text-sm font-bold text-white">{lastResult.message}</div>
                <div className="text-xs text-zinc-400 mt-0.5">
                  {lastResult.mac_only ? "Saving to this Mac" : <>Piano folder <strong className="text-zinc-200">{lastResult.folder}</strong></>}
                </div>
              </div>
            </div>
            {lastResult.needs_stop && (
              <button
                type="button"
                disabled={finishingIndex}
                onClick={handleFinishIndex}
                className="px-3 py-1.5 rounded-full bg-emerald-500 text-zinc-950 font-bold text-xs shrink-0"
              >
                {finishingIndex ? 'Indexing...' : 'Stop & Index Now'}
              </button>
            )}
          </div>

          {Boolean(lastResult.audio_jobs?.length) && (
            <button type="button" onClick={onOpenProcessing} className="text-xs font-semibold text-emerald-400">
              View Processing Queue &rarr;
            </button>
          )}
          {Boolean(lastResult.skipped?.length) && (
            <p className="text-xs text-amber-200">Skipped {lastResult.skipped?.join(', ')}</p>
          )}

          {lastResult.songs && lastResult.songs.length > 0 && (
            <div className="space-y-1 pt-2 border-t border-white/8">
              {lastResult.songs.slice(0, 15).map((song) => (
                <div
                  key={song.uid}
                  onClick={() => onPlaySongUid(song.uid)}
                  className="flex items-center gap-2.5 px-2 py-1.5 rounded-lg hover:bg-white/[0.06] cursor-pointer"
                >
                  <Artwork
                    seed={song.title}
                    src={song.artwork_url}
                    genre={song.primary_genre}
                    size="xs"
                    rounded="sm"
                  />
                  <div className="min-w-0 flex-1">
                    <div className="text-[13px] font-medium text-white truncate">{song.title}</div>
                    <div className="text-[11px] text-zinc-400 truncate">{song.artist || song.album_title}</div>
                  </div>
                  <span className="px-2.5 py-1 rounded-full bg-emerald-500 text-zinc-950 font-bold text-[11px] flex items-center gap-1 shrink-0">
                    <Play size={10} className="fill-zinc-950" /> Play
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
