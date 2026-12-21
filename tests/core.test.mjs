import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const html = readFileSync(path.join(here, '..', 'index.html'), 'utf8');
const match = html.match(/\/\* ===== CORE:START ===== \*\/([\s\S]*?)\/\* ===== CORE:END ===== \*\//);
assert.ok(match, 'index.html 中应包含 CORE:START / CORE:END 标记');

const loaded = { exports: {} };
new Function('module', 'exports', match[1])(loaded, loaded.exports);
const Core = loaded.exports;

const cue = (id, start, end, text = '字幕') => ({ id, start, end, text });
const clone = (value) => JSON.parse(JSON.stringify(value));

function utf16beBytes(text) {
  const le = Buffer.from(text, 'utf16le');
  const out = Buffer.alloc(le.length);
  for (let i = 0; i + 1 < le.length; i += 2) {
    out[i] = le[i + 1];
    out[i + 1] = le[i];
  }
  return new Uint8Array(out);
}

test('decodeBytes：自动识别 UTF-8、BOM、UTF-16 与 GB18030 回退', () => {
  const utf8 = new TextEncoder().encode('1\n00:00:01,000 --> 00:00:02,000\n中文');
  assert.deepEqual(
    [Core.decodeBytes(utf8, 'auto').label, Core.decodeBytes(utf8, 'auto').encoding],
    ['UTF-8', 'utf-8']
  );
  const withBom = new Uint8Array([0xEF, 0xBB, 0xBF, ...utf8]);
  assert.equal(Core.decodeBytes(withBom, 'auto').label, 'UTF-8 BOM');
  assert.ok(!Core.decodeBytes(withBom, 'auto').text.startsWith('\uFEFF'));

  const text = '1\n00:00:01,000 --> 00:00:02,000\nUTF-16 字幕';
  const le = new Uint8Array([0xFF, 0xFE, ...Buffer.from(text, 'utf16le')]);
  assert.equal(Core.decodeBytes(le, 'auto').label, 'UTF-16 LE');
  assert.ok(Core.decodeBytes(le, 'auto').text.includes('UTF-16 字幕'));
  const be = new Uint8Array([0xFE, 0xFF, ...utf16beBytes(text)]);
  assert.equal(Core.decodeBytes(be, 'auto').label, 'UTF-16 BE');
  assert.ok(Core.decodeBytes(be, 'auto').text.includes('UTF-16 字幕'));
});

test('decodeBytes：手动编码覆盖、解码失败中文报错与乱码容错警告', () => {
  // “1\n00:00:01,000 --> 00:00:02,000\n这是 GB18030 编码的中文字幕” 的 GB18030 字节
  const gb = new Uint8Array([
    0x31,0x0A,0x30,0x30,0x3A,0x30,0x30,0x3A,0x30,0x31,0x2C,0x30,0x30,0x30,0x20,0x2D,0x2D,0x3E,0x20,
    0x30,0x30,0x3A,0x30,0x30,0x3A,0x30,0x32,0x2C,0x30,0x30,0x30,0x0A,0xD5,0xE2,0xCA,0xC7,0x20,0x47,
    0x42,0x31,0x38,0x30,0x33,0x30,0x20,0xB1,0xE0,0xC2,0xEB,0xB5,0xC4,0xD6,0xD0,0xCE,0xC4,0xD7,0xD6,0xC4,0xBB
  ]);
  const auto = Core.decodeBytes(gb, 'auto');
  assert.equal(auto.label, 'GB18030');
  assert.equal(auto.encoding, 'gb18030');
  assert.match(auto.warning, /GB18030/);
  assert.ok(auto.text.includes('中文字幕'));

  const forced = Core.decodeBytes(gb, 'gb18030');
  assert.equal(forced.label, 'GB18030');
  assert.ok(forced.text.includes('中文字幕'));
  assert.throws(
    () => Core.decodeBytes(gb, 'utf-8'),
    (error) => error.code === 'DECODE_FAILED' && /按 UTF-8 解码失败/.test(error.message)
  );
  assert.throws(() => Core.decodeBytes(gb, 'nope'), /不支持的编码选项/);

  const utf8 = new TextEncoder().encode('1\n00:00:01,000 --> 00:00:02,000\n原始中文');
  const overridden = Core.decodeBytes(utf8, 'gb18030');
  assert.equal(overridden.label, 'GB18030');
  assert.ok(!overridden.text.includes('原始中文'), '手动按 GB18030 读取 UTF-8 文件应得到乱码，证明手动覆盖生效');
  assert.ok(Core.decodeBytes(utf8, 'utf-8').text.includes('原始中文'));

  const lossyBytes = new Uint8Array([...new TextEncoder().encode('1\n00:00:01,000 --> 00:00:02,000\n'), 0xFF, 0xFF, 0xFF]);
  const lossy = Core.decodeBytes(lossyBytes, 'auto');
  assert.equal(lossy.label, 'UTF-8 容错');
  assert.equal(lossy.lossy, true);
  assert.match(lossy.warning, /乱码/);
  assert.ok(lossy.text.includes('\uFFFD'));
});

test('parseTimeToMs：支持标准时间码与常用简写', () => {
  assert.equal(Core.parseTimeToMs('00:00:01,000'), 1000);
  assert.equal(Core.parseTimeToMs('01:02:03,004'), 3723004);
  assert.equal(Core.parseTimeToMs('1:02:03.5'), 3723500);
  assert.equal(Core.parseTimeToMs('00:00:02,5'), 2500);
  assert.equal(Core.parseTimeToMs('1:23.5'), 83500);
  assert.equal(Core.parseTimeToMs('1:23'), 83000);
  assert.equal(Core.parseTimeToMs('83.25'), 83250);
  assert.equal(Core.parseTimeToMs(' 00：00：01，250 '), 1250, '全角标点与空格应被容忍');
  assert.equal(Core.parseTimeToMs('１２.５'), 12500, '全角数字应被容忍');
  assert.equal(Core.parseTimeToMs(1234), 1234);
});

test('parseTimeToMs：拒绝越界与垃圾输入', () => {
  assert.equal(Core.parseTimeToMs('00:60:00,000'), null);
  assert.equal(Core.parseTimeToMs('00:00:60,000'), null);
  assert.equal(Core.parseTimeToMs('1:60'), null);
  assert.equal(Core.parseTimeToMs('abc'), null);
  assert.equal(Core.parseTimeToMs(''), null);
  assert.equal(Core.parseTimeToMs('-1.5'), null);
  assert.equal(Core.parseTimeToMs(-1), null);
});

test('formatTime：毫秒进位、补零、超长小时与负值钳制', () => {
  assert.equal(Core.formatTime(0), '00:00:00,000');
  assert.equal(Core.formatTime(999.6), '00:00:01,000');
  assert.equal(Core.formatTime(3723004), '01:02:03,004');
  assert.equal(Core.formatTime(360000000), '100:00:00,000');
  assert.equal(Core.formatTime(-500), '00:00:00,000');
});

test('parseSrt：容忍 BOM、CRLF、点号毫秒、缺失序号和紧凑排版', () => {
  const source = '\uFEFF1\r\n00:00:01.000 --> 00:00:03.500 X1:10 X2:20\r\n第一行\r\n第二行\r\n\r\n' +
    '00:00:04,000 --> 00:00:05,000\r\n无序号也能解析\r\n' +
    '3\r\n00:00:06,000 --> 00:00:07,250\r\n紧贴着下一条';
  const { cues, warnings } = Core.parseSrt(source);
  assert.equal(warnings.length, 0);
  assert.equal(cues.length, 3);
  assert.deepEqual(cues.map((c) => c.id), ['c1', 'c2', 'c3']);
  assert.deepEqual([cues[0].start, cues[0].end], [1000, 3500]);
  assert.equal(cues[0].text, '第一行\n第二行');
  assert.equal(cues[1].text, '无序号也能解析');
  assert.equal(cues[2].text, '紧贴着下一条');
  assert.equal(cues[2].start, 6000);
  assert.equal(cues[2].end, 7250);
});

test('parseSrt：多行文本中的空行被保留，块间空行与序号被剥离', () => {
  const source = '1\n00:00:01,000 --> 00:00:05,000\n上半句\n\n下半句\n\n2\n00:00:06,000 --> 00:00:07,000\n下一条';
  const { cues } = Core.parseSrt(source);
  assert.equal(cues[0].text, '上半句\n\n下半句');
  assert.equal(cues[1].text, '下一条');
});

test('parseSrt：跳过坏时间码、空文本保留并报错', () => {
  const source = '00:00:00,000 --> 00:00:01,000\n好的一条\n\nnot a time --> oops\n坏块\n\n3\n00:00:02,000 --> 00:00:03,000\n\n';
  const { cues, warnings } = Core.parseSrt(source);
  assert.equal(cues.length, 2);
  assert.equal(warnings.length, 1);
  assert.match(warnings[0], /1 行/);
  assert.equal(cues[1].text, '');
  assert.throws(() => Core.parseSrt('这不是字幕'), (error) => error.code === 'NO_CUES');
});

test('parseSrt：坏块夹在中间不会污染上一条字幕', () => {
  const source = '1\n00:00:01,000 --> 00:00:02,000\n好的一条\n\n2\nnot a time --> oops\n坏块的文本\n\n3\n00:00:05,000 --> 00:00:06,000\n好的下一条';
  const { cues, warnings } = Core.parseSrt(source);
  assert.equal(warnings.length, 1);
  assert.deepEqual(cues.map((c) => c.text), ['好的一条', '好的下一条']);
  assert.deepEqual(cues.map((c) => [c.start, c.end]), [[1000, 2000], [5000, 6000]]);
});

test('parseSrt：数字字幕行不会被误删', () => {
  const source = '00:00:01,000 --> 00:00:02,000\n1984\n\n00:00:03,000 --> 00:00:04,000\n第二句';
  const { cues } = Core.parseSrt(source);
  assert.equal(cues[0].text, '1984');
  assert.equal(cues[1].text, '第二句');
});

test('serializeSrt：CRLF、尾部空行、BOM 与控制文本', () => {
  const cues = [cue('c1', 1000, 2500, '  第一行\n第二行  '), cue('c2', 3000, 4000, '')];
  const out = Core.serializeSrt(cues, { eol: '\r\n', bom: true });
  assert.equal(out.charCodeAt(0), 0xFEFF);
  assert.ok(out.includes('1\r\n00:00:01,000 --> 00:00:02,500\r\n第一行\r\n第二行\r\n\r\n2\r\n00:00:03,000 --> 00:00:04,000\r\n\r\n'));
  assert.ok(out.endsWith('\r\n'));
  const round = Core.parseSrt(out);
  assert.deepEqual(round.cues.map((c) => [c.start, c.end, c.text]), [
    [1000, 2500, '第一行\n第二行'],
    [3000, 4000, '']
  ]);
  assert.ok(!Core.serializeSrt(cues, { eol: '\n' }).includes('\r'));
});

test('shiftCues：整体平移、负值钳制、不修改入参', () => {
  const input = [cue('c1', 1000, 3000, 'A'), cue('c2', 5000, 6500, 'B')];
  const before = clone(input);
  const forward = Core.shiftCues(input, 1250);
  assert.deepEqual(forward.cues.map((c) => [c.start, c.end]), [[2250, 4250], [6250, 7750]]);
  assert.equal(forward.clamped, 0);
  assert.deepEqual(input, before);

  const backward = Core.shiftCues(input, -2000);
  assert.deepEqual(backward.cues.map((c) => [c.start, c.end]), [[0, 1000], [3000, 4500]]);
  assert.equal(backward.clamped, 1);
  assert.deepEqual(input, before);
});

test('remapCues：锚点精确落位、区间外按同比例外推', () => {
  const input = [cue('c1', 0, 1000), cue('c2', 10000, 20000), cue('c3', 30000, 40000), cue('c4', 60000, 65000)];
  const result = Core.remapCues(input, { oldStart: 10000, oldEnd: 30000, newStart: 12000, newEnd: 28000 });
  assert.equal(result.ratio, 0.8);
  assert.deepEqual(result.cues.map((c) => [c.start, c.end]), [
    [4000, 4800], [12000, 20000], [28000, 36000], [52000, 56000]
  ]);
  assert.equal(result.clamped, 0);

  const clamped = Core.remapCues([cue('x', 4000, 6000)], { oldStart: 5000, oldEnd: 10000, newStart: 0, newEnd: 4000 });
  assert.deepEqual([clamped.cues[0].start, clamped.cues[0].end], [0, 800]);
  assert.equal(clamped.clamped, 1);
  const collapsed = Core.remapCues([cue('x', 1000, 2000)], { oldStart: 5000, oldEnd: 10000, newStart: 0, newEnd: 4000 });
  assert.deepEqual([collapsed.cues[0].start, collapsed.cues[0].end], [0, 0], '完全落在零点之前的字幕会被压到零点');
  assert.deepEqual(input, [cue('c1', 0, 1000), cue('c2', 10000, 20000), cue('c3', 30000, 40000), cue('c4', 60000, 65000)]);
});

test('remapCues：非法锚点抛出中文错误', () => {
  assert.throws(() => Core.remapCues([], { oldStart: 1000, oldEnd: 1000, newStart: 0, newEnd: 100 }), /源终点/);
  assert.throws(() => Core.remapCues([], { oldStart: 0, oldEnd: 1000, newStart: 500, newEnd: 500 }), /目标终点/);
  assert.throws(() => Core.remapCues([], { oldStart: 0, oldEnd: 1000, newStart: -1, newEnd: 1000 }), /目标起点/);
});

test('convertFps：23.976 与 25 的双向换算', () => {
  const input = [cue('c1', 10000, 20000, 'A')];
  const to25 = Core.convertFps(input, 23.976, 25);
  assert.ok(Math.abs(to25.ratio - 0.95904) < 1e-12);
  assert.deepEqual([to25.cues[0].start, to25.cues[0].end], [9590, 19181]);
  const back = Core.convertFps(to25.cues, 25, 23.976);
  assert.ok(Math.abs(back.cues[0].start - 10000) <= 1);
  assert.ok(Math.abs(back.cues[0].end - 20000) <= 1);
  assert.equal(input[0].start, 10000);
  assert.throws(() => Core.convertFps([], 0, 25), /大于 0/);
  assert.throws(() => Core.convertFps([], 25, NaN), /有效数字/);
});

test('diagnoseCues：重叠、倒置、过短、过长、空文本全部识别', () => {
  const cues = [
    cue('c1', 0, 1000, '正常'),
    cue('c2', 900, 1400, '重叠且过短'),
    cue('c3', 5000, 4500, '倒置'),
    cue('c4', 6000, 14000, '过长'),
    cue('c5', 15000, 15800, '   '),
    cue('c6', 16000, 16700, '边界值 700ms 不算过短')
  ];
  const report = Core.diagnoseCues(cues);
  assert.deepEqual(report.counts, { overlap: 1, invalid: 1, short: 1, long: 1, empty: 1 });
  assert.equal(report.perCue[0].messages.length, 0);
  assert.equal(report.perCue[1].overlap, true);
  assert.equal(report.perCue[1].overlapMs, 100);
  assert.equal(report.perCue[1].short, true);
  assert.equal(report.perCue[1].messages.length, 2);
  assert.equal(report.perCue[2].invalid, true);
  assert.equal(report.perCue[3].long, true);
  assert.equal(report.perCue[4].empty, true);
  assert.equal(report.cuesWithIssues, 4);
  assert.equal(report.total, 5);
  assert.equal(report.perCue[5].messages.length, 0);
  assert.equal(Core.diagnoseCues([cue('x', 0, 8000)]).counts.long, 1);
  assert.equal(Core.diagnoseCues(cues, { shortMs: 1000 }).counts.short, 3);
});

test('diagnoseCues：长字幕里嵌套多条短字幕时，每一条都算重叠', () => {
  const cues = [
    cue('a', 0, 10000, '长字幕'),
    cue('b', 1000, 2000, '嵌套一'),
    cue('c', 2500, 3500, '嵌套二'),
    cue('d', 9500, 11000, '与上一条重叠'),
    cue('e', 12000, 13000, '正常')
  ];
  const report = Core.diagnoseCues(cues);
  assert.equal(report.counts.overlap, 3);
  assert.equal(report.perCue[1].overlapMs, 9000);
  assert.equal(report.perCue[1].overlapEnd, 10000);
  assert.equal(report.perCue[1].overlapSourceIndex, 0);
  assert.match(report.perCue[1].messages[0], /与上一条重叠/, '第一条嵌套紧跟在长字幕之后');
  assert.equal(report.perCue[2].overlapMs, 7500);
  assert.equal(report.perCue[2].overlapEnd, 10000);
  assert.equal(report.perCue[2].overlapSourceIndex, 0);
  assert.match(report.perCue[2].messages[0], /与前面字幕重叠/, '第三条嵌套的“上一条”本身很短，实际冲突来自更早的长字幕');
  assert.equal(report.perCue[3].overlapMs, 500);
  assert.match(report.perCue[3].messages[0], /与前面字幕重叠/, '虽然紧邻上一条，但冲突来自更早的长字幕');
  assert.equal(report.perCue[4].overlap, false);
});

test('fixOverlaps：顺延后一条并保留时长，可连锁处理', () => {
  const input = [
    cue('c1', 0, 3000, 'A'),
    cue('c2', 2500, 4000, 'B'),
    cue('c3', 3900, 4100, 'C'),
    cue('c4', 6000, 7000, 'D')
  ];
  const before = clone(input);
  const result = Core.fixOverlaps(input, 40);
  assert.equal(result.moved, 2);
  assert.deepEqual(result.cues.map((c) => [c.start, c.end]), [[0, 3000], [3040, 4540], [4580, 4780], [6000, 7000]]);
  assert.deepEqual(result.cues.map((c) => c.end - c.start), [3000, 1500, 200, 1000]);
  assert.equal(Core.diagnoseCues(result.cues).counts.overlap, 0);
  assert.deepEqual(input, before, '不修改入参');
});

test('fixShortCues：补足最短时长且不压住下一条', () => {
  const input = [
    cue('c1', 1000, 1300, '太短'),
    cue('c2', 1300, 3000, '下一条紧贴着，无法延长'),
    cue('c3', 4000, 4300, '空间足够'),
    cue('c4', 5000, 6000, '正常'),
    cue('c5', 7000, 7200, '最后一条')
  ];
  const before = clone(input);
  const result = Core.fixShortCues(input, 700, 40);
  assert.equal(result.extended, 2);
  assert.equal(result.skipped, 1);
  assert.deepEqual(result.cues.map((c) => [c.start, c.end]), [
    [1000, 1300], [1300, 3000], [4000, 4700], [5000, 6000], [7000, 7700]
  ]);
  assert.equal(result.cues[0].end, 1300, '下一条紧贴结束时间，无法在不重叠的前提下延长');
  assert.equal(Core.diagnoseCues(result.cues).counts.overlap, 0);
  assert.deepEqual(input, before);
});

test('fixShortCues：零时长可补足，负时长不自动处理', () => {
  const result = Core.fixShortCues([cue('a', 0, 0), cue('b', 2000, 1500)], 700, 40);
  assert.deepEqual([result.cues[0].start, result.cues[0].end], [0, 700]);
  assert.deepEqual([result.cues[1].start, result.cues[1].end], [2000, 1500]);
  assert.equal(result.extended, 1);
  assert.equal(result.skipped, 0);
});

test('summarize：空列表与乱序列表', () => {
  assert.deepEqual(Core.summarize([]), { count: 0, firstStart: 0, lastEnd: 0, span: 0 });
  const summary = Core.summarize([cue('b', 5000, 7000), cue('a', 1000, 2000), cue('c', 3000, 9000)]);
  assert.deepEqual(summary, { count: 3, firstStart: 1000, lastEnd: 9000, span: 8000 });
});
test('convertAssToSrt：提取 ASS 对白、剥离样式与绘图、忽略 Comment 和空对白', () => {
  const ass = `[Script Info]
Title: demo
ScriptType: v4.00+

[V4+ Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.50,0:00:03.25,Default,,0,0,0,,{\\an8}第一句，带逗号
Dialogue: 0,0:00:02.00,0:00:04.00,Default,,0,0,0,,{\\pos(10,20)}第二句\\N换行\\h空格
Comment: 0,0:00:04.00,0:00:05.00,Default,,0,0,0,,注释不应导入
Dialogue: 0,0:00:05.00,0:00:06.10,Default,,0,0,0,,{\\p1}m 0 0 l 10 10{\\p0}
Dialogue: 0,0:00:07.00,0:00:08.00,Default,,0,0,0,,
Dialogue: 0,0:00:09.00,0:00:08.00,Default,,0,0,0,,倒置`;
  const result = Core.convertAssToSrt(ass);
  assert.equal(result.format, 'ASS');
  assert.equal(result.stats.converted, 2);
  assert.equal(result.stats.dialogueLines, 5);
  assert.equal(result.stats.commentLines, 1);
  assert.equal(result.stats.skippedEmpty, 2);
  assert.equal(result.stats.skippedDrawing, 1);
  assert.equal(result.stats.skippedInvalid, 1);
  assert.equal(result.stats.linesWithTags, 3);
  assert.equal(result.preview.length, 2);
  assert.equal(result.preview[0].text, '第一句，带逗号');
  assert.equal(result.preview[1].text, '第二句\n换行 空格');
  const parsed = Core.parseSrt(result.srt);
  assert.equal(parsed.cues.length, 2);
  assert.deepEqual([parsed.cues[0].start, parsed.cues[0].end, parsed.cues[0].text], [1500, 3250, '第一句，带逗号']);
  assert.deepEqual([parsed.cues[1].start, parsed.cues[1].end, parsed.cues[1].text], [2000, 4000, '第二句\n换行 空格']);
  assert.match(result.srt, /00:00:01,500 --> 00:00:03,250/);
  assert.match(result.srt, /00:00:02,000 --> 00:00:04,000/);
});

test('convertAssToSrt：支持 SSA 自定义 Format、Text 字段内逗号与无 Format 默认列', () => {
  const ssa = `[Script Info]
ScriptType: v4.00

[V4 Styles]
Format: Name, Fontname, Fontsize
Style: Default,Arial,20

[Events]
Format: Marked, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: Marked=0,0:00:00.50,0:00:01.25,Default,,0000,0000,0000,,你好, 世界, 第三段`;
  const result = Core.convertAssToSrt(ssa);
  assert.equal(result.format, 'SSA');
  assert.equal(result.stats.converted, 1);
  assert.equal(result.preview[0].text, '你好, 世界, 第三段');
  assert.match(result.srt, /00:00:00,500 --> 00:00:01,250/);

  const noFormat = `[Script Info]
Title: no format
[Events]
Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,没有 Format 行的默认列
Dialogue: 0,0:00:02.50,0:00:03.00,Default,,0,0,0,,第二句`;
  const plain = Core.convertAssToSrt(noFormat);
  assert.equal(plain.format, 'ASS / SSA');
  assert.equal(plain.stats.converted, 2);
  assert.equal(plain.preview[1].text, '第二句');
  assert.equal(Core.parseSrt(plain.srt).cues.length, 2);
});

test('convertAssToSrt：无可用对白、仅 Comment 或非 ASS 内容会抛出中文错误', () => {
  const onlyInfo = '[Script Info]\nTitle: x\n\n[Events]\nComment: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,只是注释';
  assert.throws(
    () => Core.convertAssToSrt(onlyInfo),
    (error) => error.code === 'NO_CONV_CUES' && /没有找到可转换的 Dialogue 对白/.test(error.message)
  );
  assert.throws(() => Core.convertAssToSrt('WEBVTT\n\n00:00:01.000 --> 00:00:02.000\n不是 ASS'), /没有找到可转换的 Dialogue 对白/);
  assert.throws(() => Core.convertAssToSrt(''), /没有找到可转换的 Dialogue 对白/);
});
