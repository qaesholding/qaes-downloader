'use strict'

// Only public, browser-readable resources from the source platform. No site credentials.
window.publicMedia = (() => {
  function kind(url) {
    if (/\.(mp4|mp3|mov|m4a|webm|ogg|wav|flac|aac)$/i.test(url.pathname)) return 'file'
    if (url.hostname === 'bsky.app' && /^\/profile\/[^/]+\/post\/[\w-]+\/?$/.test(url.pathname))
      return 'bluesky'
    if (/^\/(?:@[\w.-]+|users\/[\w.-]+\/statuses)\/\d+\/?$/.test(url.pathname)) return 'mastodon'
    if (/^\/(?:w|videos\/watch)\/[a-zA-Z0-9-]{20,40}\/?$/.test(url.pathname)) return 'peertube'
    return null
  }

  function secure(value) {
    const url = new URL(value)
    if (
      url.protocol !== 'https:' ||
      url.username ||
      url.password ||
      url.port ||
      !url.hostname.includes('.') ||
      /(?:\.local|\.localhost|\.\d+)$/i.test(url.hostname)
    )
      throw Error('url')
    return url
  }

  async function get(value, signal) {
    const response = await fetch(secure(value), {
      signal,
      mode: 'cors',
      credentials: 'omit',
      cache: 'no-store',
      referrerPolicy: 'no-referrer',
    })
    if (!response.ok) throw Error('source')
    return response
  }
  async function json(value, signal) {
    return (await get(value, signal)).json()
  }
  async function resolve(url, signal) {
    const parts = url.pathname.split('/').filter(Boolean)
    const id = parts.at(-1)
    switch (kind(url)) {
      case 'file':
        return secure(url)
      case 'mastodon': {
        const status = await json(url.origin + '/api/v1/statuses/' + id, signal)
        if (!['public', 'unlisted'].includes(status.visibility)) break
        const file = status.media_attachments?.find((item) => ['video', 'audio', 'gifv'].includes(item.type))
        return secure(file?.url)
      }
      case 'peertube': {
        const publication = await json(url.origin + '/api/v1/videos/' + id, signal)
        if (publication.privacy?.id !== 1 || publication.downloadEnabled === false || publication.isLive)
          break
        const options = [
          ...(publication.files || []),
          ...(publication.streamingPlaylists || []).flatMap((list) => list.files || []),
        ]
        const file = options
          .filter((item) => item.fileDownloadUrl || item.fileUrl)
          .sort((a, b) => (b.resolution?.id || 0) - (a.resolution?.id || 0))[0]
        return secure(file?.fileDownloadUrl || file?.fileUrl)
      }
      case 'bluesky': {
        const api = 'https://public.api.bsky.app/xrpc/'
        const handle = decodeURIComponent(parts[1])
        const did = handle.startsWith('did:')
          ? handle
          : (
              await json(
                api + 'com.atproto.identity.resolveHandle?handle=' + encodeURIComponent(handle),
                signal,
              )
            ).did
        if (!/^did:plc:[a-z2-7]{24}$/.test(did)) break
        const uri = 'at://' + did + '/app.bsky.feed.post/' + id
        const result = await json(api + 'app.bsky.feed.getPosts?uris=' + encodeURIComponent(uri), signal)
        const post = result.posts?.find((item) => item.uri === uri)
        const embed = post?.record?.embed
        const cid = (embed?.media || embed)?.video?.ref?.$link
        if (!cid || !/^b[a-z2-7]+$/.test(cid)) break
        const doc = await json('https://plc.directory/' + did, signal)
        const pds = doc.service?.find((item) => item.type === 'AtprotoPersonalDataServer')?.serviceEndpoint
        return new URL(
          secure(pds).origin +
            '/xrpc/com.atproto.sync.getBlob?did=' +
            encodeURIComponent(did) +
            '&cid=' +
            cid,
        )
      }
    }
    throw Error('source')
  }

  return { kind, resolve, get }
})()
