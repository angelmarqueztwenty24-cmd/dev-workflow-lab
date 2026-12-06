const { greet } = require("./greet");

const name = process.argv[2] ?? "world";
console.log(greet(name));
console.log(`APP_ENV=${process.env.APP_ENV ?? "(not set)"}`);
