Two things are wanted.

1. Requests end up in the wrong place. Which of two handlers answers seems to depend on which was added
   first; a request is refused as not allowed although there is a handler for it; a title with a slash
   or with odd characters in it cannot be found again by the address we wrote for it, and one request
   with a strange number in its path ended in a `ValueError`. Also, a module that failed to add its
   routes, because of a name that was taken, answered requests all the same. Make the router behave as
   README.md says.

2. Add a method `Router.mount(prefix, router, name="")`, so that a part of a site can be written as a
   router of its own.

   - It adds every route that `router` has at this moment, with the pattern `prefix` put in front of
     the route's pattern. `prefix` is a pattern as in README.md and may have parameters. The route `/`
     of the mounted router gets just `prefix` as its pattern, and the prefix `/` leaves patterns as
     they are.
   - Handlers and methods stay the same. A route with a name is named `<name>.<its name>` if `name` is
     given, and keeps its name if not. Routes without a name stay without one.
   - From then on these are ordinary routes of the router they were mounted in: all of README.md holds
     for them and for the others together. A mounted router is not changed, may be mounted several
     times, and may have routes that it got by `mount` itself. Routes added to it later do not show
     up where it was mounted before.
   - `RouteError` is raised if any of the routes could not be added by `add` with its new pattern and
     name: because of a parameter that is in the prefix and in the route, a name that is taken, a
     pattern that is there already, and so on. It is also raised if the prefix itself is not a
     pattern, or has a `rest` parameter. In all these cases none of the routes is added.
