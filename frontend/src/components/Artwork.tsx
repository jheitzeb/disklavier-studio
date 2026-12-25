import React, { useEffect, useState } from 'react'
import { Music2, Disc3, ListMusic, Heart, Radio } from 'lucide-react'

const PALETTES: [string, string][] = [
  ['#0f766e', '#134e4a'],
  ['#4338ca', '#1e1b4b'],
  ['#9333ea', '#3b0764'],
  ['#b91c1c', '#450a0a'],
  ['#0284c7', '#0c4a6e'],
  ['#d97706', '#451a03'],
  ['#059669', '#064e3b'],
  ['#db2777', '#500724'],
  ['#4f46e5', '#1e293b'],
  ['#b45309', '#3f1d0b'],
  ['#0d9488', '#1e293b'],
  ['#7c3aed', '#2e1065'],
]

export const GENRE_COLORS: Record<string, [string, string]> = {
  holiday: ['#b91c1c', '#7f1d1d'],
  classical: ['#4338ca', '#1e1b4b'],
  jazz: ['#0f766e', '#115e59'],
  broadway: ['#9333ea', '#581c87'],
  pop: ['#db2777', '#831843'],
  rock_oldies: ['#d97706', '#78350f'],
  film_disney: ['#0284c7', '#0c4a6e'],
  new_age: ['#059669', '#064e3b'],
  country_folk: ['#b45309', '#78350f'],
  family: ['#be123c', '#881337'],
  piano_solo: ['#334155', '#0f172a'],
}

function hashStr(s: string): number {
  let h = 2166136261
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return Math.abs(h)
}

export function getGradient(seed: string, genre?: string, customColor?: string): string {
  if (customColor) {
    return `linear-gradient(135deg, ${customColor} 0%, #121212 125%)`
  }
  if (genre && GENRE_COLORS[genre]) {
    const [a, b] = GENRE_COLORS[genre]
    return `linear-gradient(135deg, ${a} 0%, ${b} 100%)`
  }
  const [a, b] = PALETTES[hashStr(seed || 'piano') % PALETTES.length]
  return `linear-gradient(135deg, ${a} 0%, ${b} 100%)`
}

// Client-side cache for lazy artwork resolution
const resolvedCache = new Map<string, string>()

export const Artwork: React.FC<{
  seed: string
  src?: string
  mosaic?: string[]
  resolve?: { title?: string; artist?: string; album?: string; kind?: string; song_uid?: string }
  genre?: string
  color?: string
  kind?: 'song' | 'album' | 'playlist' | 'artist' | 'favorites' | 'network'
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'hero' | 'xl'
  rounded?: 'none' | 'sm' | 'md' | 'lg' | 'xl' | 'full'
  label?: string
  className?: string
}> = ({
  seed,
  src,
  mosaic,
  resolve,
  genre,
  color,
  kind = 'album',
  size = 'md',
  rounded = 'md',
  label,
  className = '',
}) => {
  const [imgUrl, setImgUrl] = useState<string>(src || '')
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    setFailed(false)
    if (src) {
      setImgUrl(src)
      return
    }
    if (!resolve || (!resolve.title && !resolve.artist)) {
      setImgUrl('')
      return
    }
    const cacheKey = `${resolve.kind || 'song'}|${resolve.artist || ''}|${resolve.title || ''}`
    if (resolvedCache.has(cacheKey)) {
      setImgUrl(resolvedCache.get(cacheKey) || '')
      return
    }
    let cancelled = false
    const params = new URLSearchParams({
      title: resolve.title || '',
      artist: resolve.artist || '',
      album: resolve.album || '',
      kind: resolve.kind || 'song',
      song_uid: resolve.song_uid || '',
    })
    fetch(`/api/artwork/resolve?${params.toString()}`)
      .then((r) => r.json())
      .then((d) => {
        const u = d?.url || ''
        resolvedCache.set(cacheKey, u)
        if (!cancelled && u) setImgUrl(u)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [src, resolve?.title, resolve?.artist, resolve?.kind, resolve?.song_uid])

  const dims = {
    xs: 'w-9 h-9',
    sm: 'w-10 h-10',
    md: 'w-12 h-12',
    lg: 'w-20 h-20',
    hero: 'w-24 h-24 sm:w-32 sm:h-32',
    xl: 'w-48 h-48 sm:w-56 sm:h-56',
  }[size]

  const rad = {
    none: 'rounded-none',
    sm: 'rounded',
    md: 'rounded-md',
    lg: 'rounded-lg',
    xl: 'rounded-xl',
    full: 'rounded-full',
  }[rounded]

  const iconSize = {
    xs: 15,
    sm: 17,
    md: 19,
    lg: 28,
    hero: 36,
    xl: 52,
  }[size]

  const bg =
    kind === 'favorites'
      ? 'linear-gradient(135deg, #4f46e5 0%, #db2777 100%)'
      : getGradient(seed, genre, color)

  const validMosaic = (mosaic || []).filter(Boolean)

  // Real single cover image
  if (imgUrl && !failed) {
    return (
      <div
        className={`${dims} ${rad} relative shrink-0 overflow-hidden bg-zinc-900 shadow-md select-none ${className}`}
      >
        <img
          src={imgUrl}
          alt={label || seed}
          loading="lazy"
          onError={() => setFailed(true)}
          className="w-full h-full object-cover"
        />
      </div>
    )
  }

  // Spotify-style 2x2 playlist mosaic (or single cover if 1-3 covers)
  if (validMosaic.length >= 4) {
    return (
      <div
        className={`${dims} ${rad} relative shrink-0 overflow-hidden bg-zinc-900 shadow-md grid grid-cols-2 grid-rows-2 select-none ${className}`}
      >
        {validMosaic.slice(0, 4).map((u, i) => (
          <img key={i} src={u} alt="" loading="lazy" className="w-full h-full object-cover" />
        ))}
      </div>
    )
  }
  if (validMosaic.length >= 1) {
    return (
      <div
        className={`${dims} ${rad} relative shrink-0 overflow-hidden bg-zinc-900 shadow-md select-none ${className}`}
      >
        <img src={validMosaic[0]} alt={label || seed} loading="lazy" className="w-full h-full object-cover" />
      </div>
    )
  }

  const initials = label
    ? label
        .split(/\s+/)
        .filter(Boolean)
        .slice(0, 2)
        .map((w) => w[0]?.toUpperCase())
        .join('')
    : ''

  return (
    <div
      style={{ background: bg }}
      className={`${dims} ${rad} relative shrink-0 overflow-hidden flex items-center justify-center shadow-md ring-1 ring-white/10 select-none ${className}`}
    >
      {kind === 'artist' && initials ? (
        <span
          className={`font-bold tracking-tight text-white/95 ${
            size === 'xl' ? 'text-4xl' : size === 'hero' ? 'text-2xl' : size === 'lg' ? 'text-lg' : 'text-xs'
          }`}
        >
          {initials}
        </span>
      ) : kind === 'favorites' ? (
        <Heart size={iconSize} className="text-white fill-white/90" />
      ) : kind === 'playlist' ? (
        <ListMusic size={iconSize} className="text-white/90" />
      ) : kind === 'network' ? (
        <Radio size={iconSize} className="text-white/90" />
      ) : kind === 'album' ? (
        <Disc3 size={iconSize} className="text-white/85" />
      ) : (
        <Music2 size={iconSize} className="text-white/90" />
      )}
    </div>
  )
}
