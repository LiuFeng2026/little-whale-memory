// 合并 roles/persona.md（人格）+ roles/ops.md（操作手册）→ roles/card.md
//
// 用法：node roles/build-card.mjs
// - 两份源文件顶部以 ">" 开头的说明行不会进入最终角色卡
// - 合并前检查长度（默认 6000 字，可按宿主的角色卡上限改 LIMIT）
// - 先写 .tmp 再 rename，原子替换，避免宿主读到半截文件
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const PERSONA = path.join(ROOT, 'roles', 'persona.md');
const OPS = path.join(ROOT, 'roles', 'ops.md');
const OUT = path.join(ROOT, 'roles', 'card.md');
const LIMIT = 6000;

function stripHeader(text) {
  return text
    .split('\n')
    .filter((line) => !line.startsWith('>'))
    .join('\n')
    .replace(/^\s+/, '');
}

function main() {
  for (const f of [PERSONA, OPS]) {
    if (!fs.existsSync(f)) {
      console.error(`缺少源文件：${f}`);
      process.exit(1);
    }
  }
  const persona = stripHeader(fs.readFileSync(PERSONA, 'utf8')).trim();
  const ops = stripHeader(fs.readFileSync(OPS, 'utf8')).trim();
  const body = [
    '# 角色卡',
    '',
    persona,
    '',
    '---',
    '',
    ops,
    '',
  ].join('\n');

  if (body.length > LIMIT) {
    console.error(`合并后 ${body.length} 字，超过上限 ${LIMIT}。先精简再合。`);
    process.exit(2);
  }

  const tmp = OUT + '.tmp';
  fs.writeFileSync(tmp, body, 'utf8');
  fs.renameSync(tmp, OUT);
  console.log(`已生成 ${OUT}：${body.length} 字（上限 ${LIMIT}）`);
  console.log(`  人格 ${persona.length} 字 / 操作 ${ops.length} 字`);
}

main();
