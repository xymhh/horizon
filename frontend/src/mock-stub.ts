// 生产构建的占位：next.config 在非 NEXT_PUBLIC_MOCK 构建时把 ./mock 指到这里，
// 模拟数据不会进生产包。
export async function mockApi(): Promise<any> {
  throw new Error("模拟数据未启用");
}
