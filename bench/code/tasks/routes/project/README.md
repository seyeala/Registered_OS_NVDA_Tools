# routes

Finds the handler for the path of a web request, and writes paths for handlers.

## Patterns

A pattern starts with `/` and has segments divided by `/`; `/` alone is the pattern without segments.
A segment is either literal text, written plainly (`/old books`, not `/old%20books`), or a parameter:

- `{name}` stands for one segment that is not empty;
- `{name:int}` for one segment of digits 0 to 9 and nothing else, and its value is an `int`;
- `{name:rest}` for all the segments that are left, at least one and none of them empty. Its value is
  these segments, joined by `/`. It can only be the last segment.

A pattern with an empty segment (so also one that ends with `/`), another kind of parameter, a `rest`
that is not last, or the same parameter name twice raises `RouteError`.

## Adding routes

`Router.add(pattern, handler, methods=("GET",), name=None)` adds a route. A route that accepts `GET`
accepts `HEAD` too. `RouteError` is raised if the name is taken, or if there is already a route that
accepts one of the same methods and has the same pattern but for the names of the parameters. After
any error the router is as it was before.

## Finding a route

`Router.find(method, path)` gives a `Found` with the handler and a dict of the parameters.

- The path is divided at `/` first, and then each segment is percent-decoded. So `%2F` never divides
  segments, and literals match a path in which they are encoded.
- Only routes that accept the method take part. If several fit, their patterns are compared segment by
  segment from the left. The first segment at which they are of different kinds decides: literal is
  better than `int`, `int` better than a plain parameter, and that better than `rest`. The order in
  which routes were added never matters.
- If no route fits the path, `NotFound` is raised. If some fit but none of them accepts the method,
  `NotAllowed` is raised; its `allowed` is the sorted list of all methods that they accept, each once.

## Writing a path

`Router.path(name, params)` writes the path of a named route. In each segment, everything but letters
and digits of ASCII and `-._~` is percent-encoded as UTF-8; that holds for literals and values alike.
The value of a `rest` parameter is divided at `/` and each part is encoded. `find` gives back the
values that a path was written with.

`RouteError` is raised if there is no route of this name, if a parameter is missing or not one of the
route's, or if a value does not fit: `int` takes an `int` from 0 up, the others take a `str` that they
could have as a value.
