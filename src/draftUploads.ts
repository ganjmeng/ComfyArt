import { atom } from 'tldraw'

/** Selections in one draft append in user order, even across separate drops.
 * Keep the batch busy through failures until the last queued selection settles. */
export class DraftUploads {
  readonly state = atom('draft uploads', { pending: false })
  private tail = Promise.resolve()

  enqueue<T>(work: () => Promise<T>) {
    this.state.set({ pending: true })
    const result = this.tail.then(work)
    const finish = () => {
      if (this.tail === next) this.state.set({ pending: false })
    }
    const next = result.then(finish, finish)
    this.tail = next
    return result
  }
}
