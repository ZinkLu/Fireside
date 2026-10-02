const DIGITS = ["零", "一", "二", "三", "四", "五", "六", "七", "八", "九"];

/** 1–99 的中文数字；其他回退阿拉伯数字。 */
export function chineseNumeral(n: number): string {
  if (!Number.isInteger(n) || n <= 0 || n >= 100) return String(n);
  if (n < 10) return DIGITS[n];
  const tens = Math.floor(n / 10);
  const ones = n % 10;
  return `${tens === 1 ? "" : DIGITS[tens]}十${ones ? DIGITS[ones] : ""}`;
}

/** "第十二幕"；≥100 回退 "第 100 幕"。 */
export function actDepthLabel(depth: number): string {
  if (depth >= 100 || depth <= 0) return `第 ${String(depth)} 幕`;
  return `第${chineseNumeral(depth)}幕`;
}

/** 客户端镜像的"像是台词"提示（服务端 looks_like_dialogue 为准）。 */
export function looksLikeDialogue(text: string): boolean {
  if (/[「“"][^」”"]{2,}[」”"]/.test(text) && /(说|道|喊|问|答|叫)/.test(text)) return true;
  const speakerLines = text.split(/\r?\n/).filter((l) => /^\s*[\p{L}]{1,8}[：:]/u.test(l));
  return speakerLines.length >= 2;
}
