// 作为 bdown 的 --import 预加载模块。禁止向字幕 CDN 传递身份信息。
import {readFile} from 'node:fs/promises'
import {homedir} from 'node:os'
import {join} from 'node:path'
import {pathToFileURL} from 'node:url'

const request = globalThis.fetch
// 独立搜索入口只访问视频搜索页，不向下载器或 Python 暴露授权和响应正文。
export async function publicPage(term, page, cookie) {
  if (!cookie) throw Error('AUTH_REQUIRED')
  if (!term || term.length > 160 || ![1,2,3].includes(page)) throw Error('SEARCH_INPUT')
  const url = new URL('https://search.bilibili.com/video')
  url.search = new URLSearchParams({keyword:term, page:String(page)})
  const response = await request(url, {
    headers:{cookie, 'user-agent':'Mozilla/5.0 bilidown-cli/0.1', accept:'text/html'},
    redirect:'manual', signal:AbortSignal.timeout(30000)
  })
  if (response.status >= 300 && response.status < 400 &&
      /login|passport|verify|captcha|安全验证|验证码|v_voucher|geetest|(?:352|412|429)\b/i.test(response.headers.get('location') || ''))
    throw Error('LOGIN_OR_VERIFY')
  if (!response.ok) throw Error('HTTP ' + response.status)
  const html = await response.text()
  const code = html.match(/(-(?:352|412|429))\b|(?:["']?code["']?\s*:\s*["']?|^\s*)(-(?:101|10403))\b/i)
  if (code) throw Error('API_ERROR ' + (code[1] || code[2]))
  if (/v_voucher/i.test(html)) throw Error('V_VOUCHER')
  if (/验证码|安全验证|访问过于频繁|异常访问|风控验证|请先登录|登录后(?:查看|搜索)|captcha|geetest|need_login|<title[^>]*>[^<]*(?:登录|验证|412|429)|passport\.bilibili\.com\/login\?gourl=/i.test(html))
    throw Error('LOGIN_OR_VERIFY')
  if (!response.headers.get('content-type')?.includes('text/html')) throw Error('SEARCH_FORMAT')
  // 只接收搜索结果的公开视频链接，不执行网页脚本，也不读取推荐请求。
  const markup = html.replace(/<(script|style|template)\b[^>]*>[\s\S]*?<\/\1>|<!--[\s\S]*?-->/gi, '')
  if (/没有找到相关|没有搜到|暂无搜索结果|未找到相关|没有相关视频|抱歉，未找到/.test(markup)) return []
  const ids = new Set()
  for (const m of markup.matchAll(/<a\b[^>]*\shref\s*=\s*["'](?:(?:https:)?\/\/www\.bilibili\.com)?\/(?:zh-(?:Hans|Hant)\/)?video\/(BV[0-9A-Za-z]{10})(?=[/?#'"])/gi))
    ids.add(m[1])
  if (ids.size) return [...ids]
  if (/<script\b/i.test(html) && /id=["'](?:app|__nuxt|root|search-app)["']/i.test(markup))
    throw Error('SEARCH_RENDER_REQUIRED')
  throw Error('SEARCH_NO_RESULTS_MARKUP')
}

export function searchFailure(error) {
  const known = /^(?:AUTH_REQUIRED|SEARCH_(?:INPUT|FORMAT|NO_RESULTS_MARKUP|RENDER_REQUIRED)|HTTP \d{3}|API_ERROR -\d+|V_VOUCHER|LOGIN_OR_VERIFY)$/
  if (known.test(error.message)) return error.message
  const code = error.cause?.code || error.code
  if (/^(?:ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|ECONNREFUSED|UND_ERR_(?:SOCKET|CONNECT_TIMEOUT|HEADERS_TIMEOUT|BODY_TIMEOUT))$/.test(code))
    return 'SEARCH_' + code
  return error.name === 'TimeoutError' ? 'SEARCH_TIMEOUT' : 'SEARCH_FAILED'
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  try {
    const cookie = await readFile(join(homedir(),'.bdown','cookie.txt'),'utf8').catch(() => '')
    const result = await publicPage(process.argv[2],Number(process.argv[3]),cookie.trim())
    process.stdout.write(JSON.stringify(result))
  } catch (error) {
    process.stderr.write(searchFailure(error))
    process.exitCode = 1
  }
}
let view
let last = 0
const mediaHost = host => /\.(hdslb\.com|bilivideo\.(com|cn))$/.test(host)
const streams = new Map()
const alternates = new Map()
function trustedMedia(url) {
  return url.protocol === 'https:' && !url.port && !url.username && !url.password && mediaHost(url.hostname)
}
// 仅写固定阶段名和固定类别。bdown 会将 fetch cause 丢弃，不能把原始异常带出子进程。
const mark = (stage, code) => process.stderr.write('INTAKE ' + stage + ' ' + code + '\n')
globalThis.fetch = async function guarded(input, options = {}, hops = 0, inherited = '') {
  const url = new URL(input)
  if (url.protocol !== 'https:' || url.port || url.username || url.password) throw Error('URL')
  const api = url.hostname === 'api.bilibili.com'
  const stage = inherited || (api ? (url.pathname.endsWith('/playurl') ? 'playurl' :
    url.pathname.endsWith('/view') ? 'view' : 'subtitle') : streams.get(url.href) || 'cdn')
  mark(stage, 'START')
  const headers = new Headers(options.headers)
  if (!api) {
    if (!mediaHost(url.hostname)) throw Error('HOST')
    headers.delete('cookie')
    headers.delete('authorization')
  } else if (url.pathname === '/x/player/v2') {
    const cid = url.searchParams.get('cid')
    const page = process.argv[process.argv.indexOf('--page') + 1]
    if (!headers.has('cookie')) throw Error('LOGIN_OR_VERIFY')
    if (!view || view.bvid !== url.searchParams.get('bvid') ||
        !view.pages.some(p => String(p.cid) === cid && String(p.page) === page)) throw Error('PAGE_MISMATCH')
    // 使用已核对的 AID + CID 直接查一次授权字幕，不重试其他接口。
    url.pathname = '/x/player/wbi/v2'
    url.search = new URLSearchParams({aid: view.aid, cid})
  }
  const delay = last + 6000 - Date.now()
  if (delay > 0) await new Promise(resolve => setTimeout(resolve, delay))
  last = Date.now()
  // API 禁止跟随跳转。媒体 CDN 只能按本次响应的指示转到另一个受信媒体地址。
  let res
  try {
    res = await request(url, {...options, headers, redirect: 'manual'})
  } catch (error) {
    const code = error.cause?.code || error.code
    mark(stage, /^(ECONNRESET|ETIMEDOUT|EAI_AGAIN|ENOTFOUND|ECONNREFUSED|EPIPE|UND_ERR_(SOCKET|CONNECT_TIMEOUT|HEADERS_TIMEOUT|BODY_TIMEOUT))$/.test(code)
      ? code : 'FETCH_ERROR')
    throw error
  }
  if (res.status >= 300 && res.status < 400) {
    const location = res.headers.get('location') || ''
    await res.body?.cancel()
    const verification = /login|passport|captcha|verify|safecenter|challenge|risk.control|geetest|v_voucher|验证码|登录|风控|\/-?(352|412|429)(?:\b|\/)/i.test(location)
    if (verification) {
      mark(stage,'LOGIN_OR_VERIFY')
      throw Error('LOGIN_OR_VERIFY')
    }
    const reject = reason => {
      mark(stage, reason)
      throw Error('UNEXPECTED_REDIRECT')
    }
    if (api || !location || !URL.canParse(location,url) || ![301,302,303,307,308].includes(res.status) ||
        (options.method || 'GET') !== 'GET' || !process.argv.includes('video'))
      reject('REDIRECT_POLICY')
    if (hops >= 2) reject('REDIRECT_LIMIT')
    const target = new URL(location, url)
    if (target.username || target.password) reject('REDIRECT_AUTH')
    if (target.protocol !== 'https:') reject('REDIRECT_PROTOCOL')
    if (!mediaHost(target.hostname)) {
      if (/^(?:\d{1,3}\.){3}\d{1,3}$|^\[/.test(target.hostname)) reject('REDIRECT_IP')
      if (/(^|\.)bilibili\.com$/.test(target.hostname)) reject('REDIRECT_PLATFORM')
      // 不访问域名白名单以外的目标。仅当跳转指向同一媒体文件且原 DASH 响应
      // 列出了该条流的受信备用地址，才可使用一次。禁止处理 API、验证页或错误响应。
      const backup = alternates.get(url.href)
      const file = url.pathname.split('/').at(-1)
      if (backup && !hops && /\.(m4s|mp4)$/i.test(file) && target.pathname.endsWith('/'+file)) {
        mark(stage,'OFFICIAL_MEDIA_BACKUP')
        return guarded(backup, {...options, headers}, 1, stage)
      }
      reject('REDIRECT_HOST')
    }
    if (target.port) reject(target.port === '4483' ? 'REDIRECT_TLS_4483' : 'REDIRECT_PORT')
    if (target.href === url.href) reject('REDIRECT_LOOP')
    mark(stage,'MEDIA_REDIRECT')
    return guarded(target, {...options, headers}, hops + 1, stage)
  }
  if (!res.ok) {
    mark(stage,'HTTP '+res.status)
    throw Error('HTTP ' + res.status)
  }
  if (res.headers.get('content-type')?.includes('html')) {
    const html = await res.text()
    if (/验证码|登录|风控|访问过于频繁|安全验证|captcha|login|verify|v_voucher|-(?:352|412|429)\b/i.test(html)) throw Error('LOGIN_OR_VERIFY')
    throw Error('UNEXPECTED_HTML')
  }
  if (api) {
    const {code, data, message, v_voucher} = await res.clone().json()
    if ([-101, -352, -412, -429, -10403].includes(Number(code)) ||
        v_voucher || data?.v_voucher || data?.need_login_subtitle || data?.subtitle?.need_login_subtitle ||
        /验证码|登录|风控|访问过于频繁|安全验证|captcha|login/i.test(message || '')) {
      mark(stage,v_voucher || data?.v_voucher ? 'V_VOUCHER' : 'LOGIN_OR_VERIFY')
      throw Error('LOGIN_OR_VERIFY ' + code)
    }
    if (code || !data) throw Error('API_ERROR ' + code)
    if (url.pathname === '/x/web-interface/view') view = data
    if (url.pathname === '/x/player/wbi/v2' && !Array.isArray(data.subtitle?.subtitles))
      throw Error('UNKNOWN_CC')
    if (url.pathname === '/x/player/playurl' && data.dash?.video?.length) {
      // bdown 默认按带宽从高到低选流，限定在最低可用高度。
      const height = Math.min(...data.dash.video.map(v => v.height))
      data.dash.video = data.dash.video.filter(v => v.height === height)
      for (const kind of ['video','audio']) {
        for (const item of data.dash[kind] || []) {
          if (!item.baseUrl && !item.base_url) continue
          const stream = new URL(item.baseUrl || item.base_url)
          streams.set(stream.href,kind+'_cdn')
          for (const backup of item.backupUrl || item.backup_url || []) {
            if (!URL.canParse(backup)) continue
            const candidate = new URL(backup)
            if (trustedMedia(candidate) && candidate.href !== stream.href) {
              alternates.set(stream.href,candidate)
              break
            }
          }
        }
      }
      return Response.json({code, data})
    }
  }
  return res
}
