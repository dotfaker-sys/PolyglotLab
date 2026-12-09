// 错误态：非法 renderer 配置必须失败，且诊断可捕获；平台不得把它当作成功帧。
import { createTestRenderer } from "@opentui/core/testing";

try {
  await createTestRenderer({ width: -1, height: 0 });
  console.error("NEGATIVE_SPIKE_UNEXPECTED_SUCCESS: 非法尺寸被静默接受");
  process.exit(0); // 由外层判定为「错误态未触发」
} catch (err) {
  const msg = err instanceof Error ? err.message : String(err);
  console.error(`NEGATIVE_SPIKE_EXPECTED_FAILURE: ${msg}`);
  process.exit(2); // 预期的非零退出，外层据此确认「错误态可判别」
}
