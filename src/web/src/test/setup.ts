import "@testing-library/jest-dom/vitest";

// jsdom 没有 ResizeObserver：Radix 浮层的尺寸监听与虚拟列表都会用到，这里给一个不做事的实现。
class ResizeObserverStub implements ResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
vi.stubGlobal("ResizeObserver", ResizeObserverStub);
