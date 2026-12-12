import fs from 'node:fs';
import {join} from 'node:path';
import {homedir} from 'node:os';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';

const dsh = join(process.env.APPDATA, 'npm/node_modules/@deepseek-ai/dsh/package.json');
const llm = createRequire(dsh).resolve('@deepseek-ai/dsh-llm');
const {createUserMessage} = await import(pathToFileURL(llm));
const root = process.env.AGENTBUS_HOME || join(homedir(), '.agentbus');
export const inject = ['agents'];

export function apply(ctx) {
  for (const dir of ['live', 'relay']) fs.mkdirSync(join(root, dir), {recursive:true});
  let last = 0;
  function poll() {
    try {
      const agents = new Map(Array.from(ctx.agents.list(), a => [a.id, a]));
      if (Date.now() - last > 4000) {
        for (const id of agents.keys()) {
          if (!/^[\w-]+$/.test(id)) continue;
          const file = join(root, 'live', id+'.json');
          let title = id;
          try {
            const record = join(homedir(), '.dsh/storages/session_projcache/sessions', id+'.json');
            title = JSON.parse(fs.readFileSync(record)).record.rows.title.val || id;
          } catch {}
          fs.writeFileSync(file, JSON.stringify({id, title, cwd:process.cwd(), pid:process.pid}));
        }
        last = Date.now();
      }
      for (const name of fs.readdirSync(join(root, 'relay'))) {
        if (!name.endsWith('.json')) continue;
        const path = join(root, 'relay', name);
        const {id, text} = JSON.parse(fs.readFileSync(path));
        const agent = agents.get(id);
        if (!agent) continue;
        const msg = createUserMessage({content:[{type:'text',text}],
          source:{kind:'agentbus', form:'relay', summary:'AgentBus peer message'}});
        if (agent.status === 'idle') agent.followup(msg);
        else agent.inject(msg);
        fs.unlinkSync(path);
      }
    } catch (err) { console.error('[agentbus]', err.message); }
  }
  ctx.effect(() => {
    const timer = setInterval(poll, 1000);
    return () => clearInterval(timer);
  });
}