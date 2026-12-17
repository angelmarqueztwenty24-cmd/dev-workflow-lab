import { setupServer } from "msw/node";

// Tests add their own handlers with server.use(...). The default is: nothing is allowed.
export const server = setupServer();
