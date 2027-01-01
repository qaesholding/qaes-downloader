// node --test tests/mobile.test.cjs. Only public-shaped fixtures, no network.
const { test } = require('node:test')
const { strict: assert } = require('node:assert')
const { readFileSync } = require('node:fs')
const { join } = require('node:path')
const { runInNewContext } = require('node:vm')

function resolver(routes) {
  const window = {}
  const fetch = async (url, options) => {
    assert.equal(options.credentials, 'omit')
    assert.equal(options.referrerPolicy, 'no-referrer')
    assert.equal(options.mode, 'cors')
    assert.equal(url.protocol, 'https:')
    const body = routes[url.href]
    assert(body, 'Unexpected request to ' + url)
    return { ok: true, json: async () => body }
  }
  runInNewContext(readFileSync(join(__dirname, '../site/public-media.js'), 'utf8'), { window, fetch, URL })
  return (link) => window.publicMedia.resolve(new URL(link))
}

test('Direct links are limited to public HTTPS media without credentials', async () => {
  const resolve = resolver({})
  const original = 'https://media.example.org/path/video.mp4?version=3'
  assert.equal((await resolve(original)).href, original)
  for (const url of [
    'file:///a.mp4',
    'http://host.example/a.mp4',
    'https://example:a@host.example/a.mp4',
    'https://127.0.0.1/a.mp4',
    'https://host.local/a.mp4',
    'https://other.example/profile',
  ]) {
    await assert.rejects(resolve(url))
  }
})

test('Mastodon requires a publicly accessible attachment', async () => {
  const media = 'https://files.example.org/recording.mp4'
  const status = { visibility: 'public', media_attachments: [{ type: 'video', url: media }] }
  const resolve = resolver({ 'https://social.example.org/api/v1/statuses/42': status })
  const link = 'https://social.example.org/@qaes/42'
  assert.equal((await resolve(link)).href, media)
  status.visibility = 'private'
  await assert.rejects(resolve(link))
})

test('PeerTube respects the download setting and uses the highest available resolution', async () => {
  const id = '12345678-1234-1234-1234-123456789abc'
  const file = (height) => ({
    fileDownloadUrl: 'https://media.example.org/' + height + '.mp4',
    resolution: { id: height },
  })
  const video = { privacy: { id: 1 }, files: [file(240)], streamingPlaylists: [{ files: [file(1080)] }] }
  const resolve = resolver({ ['https://tube.example.org/api/v1/videos/' + id]: video })
  const link = 'https://tube.example.org/w/' + id
  assert.equal((await resolve(link)).href, file(1080).fileDownloadUrl)
  video.downloadEnabled = false
  await assert.rejects(resolve(link))
})

test('Bluesky resolves the public post to its own PDS video', async () => {
  const did = 'did:plc:' + 'a'.repeat(24)
  const uri = 'at://' + did + '/app.bsky.feed.post/abc'
  const cid = 'b' + 'c'.repeat(57)
  const api = 'https://public.api.bsky.app/xrpc/'
  const resolve = resolver({
    [api + 'com.atproto.identity.resolveHandle?handle=example.org']: { did },
    [api + 'app.bsky.feed.getPosts?uris=' + encodeURIComponent(uri)]: {
      posts: [{ uri, record: { embed: { video: { ref: { $link: cid } } } } }],
    },
    ['https://plc.directory/' + did]: {
      service: [{ type: 'AtprotoPersonalDataServer', serviceEndpoint: 'https://pds.example.org' }],
    },
  })
  const media = await resolve('https://bsky.app/profile/example.org/post/abc')
  assert.equal(media.origin, 'https://pds.example.org')
  assert.equal(media.searchParams.get('did'), did)
  assert.equal(media.searchParams.get('cid'), cid)
})
