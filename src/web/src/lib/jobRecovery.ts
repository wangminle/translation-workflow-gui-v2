export function isTerminalJobStatus(status: string): boolean {
  return ["succeeded", "failed", "interrupted"].includes(status);
}

export function shouldForgetJobError(error: unknown): boolean {
  return (error as { status?: number } | null)?.status === 404;
}
