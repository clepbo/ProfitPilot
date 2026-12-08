/**
 * Files chosen on the Data uploads screen, held in memory for the moment it
 * takes to create the upload and open it. The upload screen takes them and
 * sends them, so choosing files is one step. Nothing is stored.
 */
const waiting = new Map<string, File[]>();

export function handOff(uploadId: string, files: File[]): void {
  waiting.set(uploadId, files);
}

/** The files handed to this upload, once; later calls get nothing. */
export function takeHandOff(uploadId: string): File[] {
  const files = waiting.get(uploadId) ?? [];
  waiting.delete(uploadId);
  return files;
}
