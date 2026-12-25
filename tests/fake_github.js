// Fake GitHub for testing ppm login/publish end to end. Uses the REAL validate.py and build_index.py on a real git repo.
// usage: node fake_github.js <registry-repo-dir> <port> <login> [2fa=true|false]
const http = require('http'), cp = require('child_process'), fs = require('fs'), path = require('path');
const [repoDir, port, LOGIN, TFA] = [process.argv[2], +process.argv[3], process.argv[4] || 'alice', process.argv[5] !== 'false'];
const TOKEN = 'gho_faketoken123';
const git = (...a) => cp.execFileSync('git', ['-C', repoDir, ...a], { encoding: 'utf8' }).trim();
const py = (...a) => { try { return { ok: true, out: cp.execFileSync('python', ['-I', ...a], { cwd: repoDir, encoding: 'utf8' }) }; } catch (e) { return { ok: false, out: (e.stdout || '') + (e.stderr || '') }; } };
let polls = 0, forks = {}, prs = [], comments = {};
const send = (res, code, obj) => { const b = JSON.stringify(obj); res.writeHead(code, { 'Content-Type': 'application/json' }); res.end(b); };
const body = (req) => new Promise(r => { const c = []; req.on('data', d => c.push(d)); req.on('end', () => { const s = Buffer.concat(c).toString(); try { r(JSON.parse(s)); } catch { r({}); } }); });
http.createServer(async (req, res) => {
  const u = req.url.split('?')[0], m = req.method; let b = {};
  if (m !== 'GET') b = await body(req);
  console.log(m, u);
  if (u.startsWith('/raw/')) { const f = path.join(repoDir, u.slice(5)); if (fs.existsSync(f) && fs.statSync(f).isFile()) { res.writeHead(200); return res.end(fs.readFileSync(f)); } res.writeHead(404); return res.end('nope'); }
  if (u === '/login/device/code') return send(res, 200, { device_code: 'dev123', user_code: 'ABCD-1234', verification_uri: 'http://localhost/login/device', expires_in: 60, interval: 1 });
  if (u === '/login/oauth/access_token') { polls++; return send(res, 200, polls < 2 ? { error: 'authorization_pending' } : { access_token: TOKEN, token_type: 'bearer' }); }
  const auth = req.headers['authorization'] === 'Bearer ' + TOKEN;
  if (!auth) return send(res, 401, { message: 'Bad credentials' });
  if (u === '/user') return send(res, 200, { login: LOGIN, id: 4242, two_factor_authentication: TFA });
  let mm;
  // test only: a maintainer presses Merge on a pull request that waits
  if ((mm = u.match(/^\/test\/accept\/(\d+)$/))) { git('merge', '-q', '--no-edit', 'pr' + mm[1]); prs[+mm[1] - 1].merged = true; py('tools/build_index.py'); git('add', '-A'); git('-c', 'user.name=x', '-c', 'user.email=x@x', 'commit', '-q', '-m', 'index', '--allow-empty'); return send(res, 200, {}); }
  if ((mm = u.match(/^\/repos\/([^/]+)\/([^/]+)\/forks$/)) && m === 'POST') { forks[LOGIN] = {}; return send(res, 202, { full_name: LOGIN + '/' + mm[2] }); }
  if ((mm = u.match(/^\/repos\/([^/]+)\/([^/]+)$/)) && m === 'GET') return send(res, 200, { full_name: mm[1] + '/' + mm[2] });
  if (u.match(/\/git\/ref\/heads\/main$/)) return send(res, 200, { object: { sha: git('rev-parse', 'main') } });
  if ((mm = u.match(/^\/repos\/[^/]+\/[^/]+\/git\/refs$/)) && m === 'POST') { forks[LOGIN][b.ref] = { base: b.sha, files: {} }; return send(res, 201, {}); }
  if ((mm = u.match(/^\/repos\/[^/]+\/[^/]+\/contents\/(.+)$/)) && m === 'PUT') { for (const who of [b.author, b.committer]) if (!who || who.email !== '4242+' + LOGIN + '@users.noreply.github.com') return send(res, 400, { message: 'would show the private email address' }); forks[LOGIN]['refs/heads/' + b.branch].files[decodeURIComponent(mm[1])] = Buffer.from(b.content, 'base64'); return send(res, 201, {}); }
  if (u.match(/\/pulls$/) && m === 'POST') {
    const br = b.head.split(':')[1], f = forks[LOGIN]['refs/heads/' + br], n = prs.length + 1, bb = 'pr' + n;
    git('checkout', '-q', '-b', bb, f.base);
    for (const [p, d] of Object.entries(f.files)) { fs.mkdirSync(path.dirname(path.join(repoDir, p)), { recursive: true }); fs.writeFileSync(path.join(repoDir, p), d); }
    git('add', '-A'); git('-c', 'user.name=x', '-c', 'user.email=x@x', 'commit', '-q', '-m', 'pr', '--allow-empty');
    git('checkout', '-q', 'main');
    // the "workflow": validate with the real validator, merge if OK
    const v = py('tools/validate.py', '--base', f.base, '--head', bb, '--author', LOGIN);
    const pr = { number: n, merged: false, state: 'open', html_url: 'http://fake/pr/' + n };
    if (v.ok && v.out.includes('VERDICT: review')) comments[n] = [{ body: v.out }];
    else if (v.ok) { git('merge', '-q', '--ff-only', bb); pr.state = 'closed'; comments[n] = [{ body: 'PUBLISHED: it can be installed within a few minutes.' }]; py('tools/build_index.py'); git('add', '-A'); git('-c', 'user.name=x', '-c', 'user.email=x@x', 'commit', '-q', '-m', 'index', '--allow-empty'); }
    else { comments[n] = [{ body: v.out }]; }
    prs.push(pr); return send(res, 201, pr);
  }
  if ((mm = u.match(/\/pulls\/(\d+)$/))) return send(res, 200, prs[+mm[1] - 1]);
  if ((mm = u.match(/\/issues\/(\d+)\/comments$/))) return send(res, 200, comments[+mm[1]] || []);
  send(res, 404, { message: 'Not Found: ' + u });
}).listen(port, '127.0.0.1', () => console.log('fake github on', port));
