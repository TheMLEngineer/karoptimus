// Some workers, one for each core that the page uses. Asking one gives a promise; ending the crew stops all at once.
export class Crew {
  constructor(size, plain = false) {
    this.waiting = new Map();
    this.next = 0;
    this.workers = Array.from({ length: size }, () => {
      const worker = new Worker(new URL(plain ? "./worker.js?plain" : "./worker.js", import.meta.url), { type: "module" });
      worker.onmessage = ({ data }) => this.answer(data.number, data.error && new Error(data.error), data.answer);
      worker.onerror = event => {
        event.preventDefault();
        for (const number of [...this.waiting.keys()]) this.answer(number, new Error("a worker of this page didn't start"));
      };
      return worker;
    });
  }

  answer(number, error, answer) {
    const { good, bad } = this.waiting.get(number) || {};
    this.waiting.delete(number);
    if (good) error ? bad(error) : good(answer);
  }

  ask(place, job, how) {
    return new Promise((good, bad) => {
      const number = this.next++;
      this.waiting.set(number, { good, bad });
      this.workers[place].postMessage({ number, job, how });
    });
  }

  all(job, how) {
    return Promise.all(this.workers.map((_, place) => this.ask(place, job, typeof how === "function" ? how(place) : how)));
  }

  end() {
    for (const worker of this.workers) worker.terminate();
    for (const number of [...this.waiting.keys()]) this.answer(number, new Error("stopped"));
  }
}
