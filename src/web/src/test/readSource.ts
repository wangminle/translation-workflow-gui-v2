/**
 * 测试里读取仓库源码（样式表、文案表）。
 *
 * Vitest 默认把 CSS 导入替换成空串，而前端 tsconfig 不含 Node 类型；
 * 这里只声明用到的两个内置模块，运行时再动态加载。
 */
interface FsLike { readFileSync: (path: string, encoding: string) => string }
interface PathLike { resolve: (...parts: string[]) => string }

const cache = new Map<string, string>();

export async function readSource(relative: string): Promise<string> {
  const hit = cache.get(relative);
  if (hit !== undefined) return hit;
  const fs = (await import("node:fs" as string)) as FsLike;
  const path = (await import("node:path" as string)) as PathLike;
  const cwd = (globalThis as unknown as { process: { cwd: () => string } }).process.cwd();
  const text = fs.readFileSync(path.resolve(cwd, relative), "utf8");
  if (!text) throw new Error(`没有读到 ${relative} 的内容`);
  cache.set(relative, text);
  return text;
}
