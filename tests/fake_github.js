// A pretend GitHub for testing ppm login and publish. It runs the real tools/publish.py on a real git repository.
// usage: node fake_github.js <folder of the list, with an origin> <port> <login> <user number>
const http = require('http'), cp = require('child_process'), fs = require('fs'), path = require('path');
const [repoDir, port, LOGIN, ID] = [process.argv[2], +process.argv[3], process.argv[4], +process.argv[5]];
let polls = 0, turn = 0, token = '', refresh = '', gists = {}, issues = [], log = [], gistNo = 0;
const send = (res, code, obj) => { res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(obj === undefined ? '' : JSON.stringify(obj)); };
const read = (req) => new Promise(r => { const c = []; req.on('data', d => c.push(d)); req.on('end', () => { try { r(JSON.parse(Buffer.concat(c).toString())); } catch { r({}); } }); });
const newToken = () => { token = 'ghu_' + LOGIN + ++turn; refresh = 'ghr_' + LOGIN + turn; return { access_token: token, refresh_token: refresh, expires_in: 28800, token_type: 'bearer' }; };
http.createServer(async (req, res) => {
  const u = req.url.split('?')[0], m = req.method, b = m === 'GET' ? {} : await read(req); let mm;
  if (!u.startsWith('/raw/') && !u.startsWith('/test/')) log.push(m + ' ' + u);
  if (u === '/test/log') return send(res, 200, { log, gists: Object.keys(gists).length, issues });
  if (u === '/test/revoke') { token = refresh = ''; return send(res, 200, {}); }
  if (u.startsWith('/raw/')) { const f = path.join(repoDir, u.slice(5)); if (fs.existsSync(f) && fs.statSync(f).isFile()) { res.writeHead(200); return res.end(fs.readFileSync(f)); } res.writeHead(404); return res.end('nope'); }
  if ((mm = u.match(/^\/([^/]+)\/([0-9a-f]+)\/raw\/(part\d\.txt)$/)) && mm[1] === LOGIN && gists[mm[2]]) { res.writeHead(200); return res.end(gists[mm[2]][mm[3]].content); }
  if (u === '/login/device/code') return b.scope ? send(res, 400, { error: 'asks for too much' }) : send(res, 200, { device_code: 'dev123', user_code: 'ABCD-1234', verification_uri: 'http://localhost/login/device', expires_in: 60, interval: 1 });
  if (u === '/login/oauth/access_token') {
    if (b.grant_type === 'refresh_token') return send(res, 200, refresh && b.refresh_token === refresh ? newToken() : { error: 'bad_refresh_token' });
    return send(res, 200, ++polls < 2 ? { error: 'authorization_pending' } : newToken());
  }
  if (!token || req.headers['authorization'] !== 'Bearer ' + token) return send(res, 401, { message: 'Bad credentials' });
  if (u === '/user') return send(res, 200, { login: LOGIN, id: ID });
  if (u === '/gists' && m === 'POST') { const id = (++gistNo).toString(16).padStart(32, 'a'); if (b.public) return send(res, 422, { message: 'should be secret' }); gists[id] = b.files; return send(res, 201, { id }); }
  if ((mm = u.match(/^\/gists\/(\w+)$/)) && m === 'DELETE') { delete gists[mm[1]]; return send(res, 204); }
  if (u === '/repos/team/pkgs/issues' && m === 'POST') {
    const is = { number: issues.length + 1, title: b.title, html_url: 'http://fake/issues/' + (issues.length + 1), comments: [{ user: { login: 'mallory' }, body: 'PUBLISHED: not really' }] };
    issues.push(is); send(res, 201, is);
    // what .github/workflows/publish.yml does
    if (b.title.startsWith('Publish ')) cp.execFile('python', ['-I', 'tools/publish.py'], { cwd: repoDir, encoding: 'utf8', env: { ...process.env, PPM_GISTS: 'http://127.0.0.1:' + port, BODY: b.body, LOGIN, USER_ID: '' + ID } },
      (e, out, err) => is.comments.push({ user: { login: 'github-actions[bot]' }, body: out.startsWith('PUBLISH') ? out : 'PUBLISH REJECTED:\n\n    - The check itself failed. ' + err }));
    return;
  }
  if ((mm = u.match(/^\/repos\/team\/pkgs\/issues\/(\d+)\/comments$/))) return send(res, 200, issues[+mm[1] - 1].comments);
  send(res, 404, { message: 'Not Found: ' + u });
}).listen(port, '127.0.0.1', () => console.log('fake github on', port));
