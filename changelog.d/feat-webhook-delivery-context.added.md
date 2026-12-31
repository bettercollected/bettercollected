- A webhook delivery says where it comes from: the workspace, the form (slug, title, public
  link, language and the version that was filled in) and the title and type of each question
  that is sent, in the form's order, with hidden fields marked as such. Test events say it
  too. The fields a delivery had stay as they were and these come after them, in the signed
  format only. Two things to check before you upgrade: a receiver that refuses fields it does
  not know has to allow them, and `API_CLIENT_URL` has to be the address your forms are on,
  as the link starts with it (docs/webhooks.md#where-a-delivery-comes-from).
