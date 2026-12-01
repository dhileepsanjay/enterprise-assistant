# Questions your submission must answer

Run these against your system and paste the results into your README. For each one, show the route you chose (`sql`, `documents`, or `hybrid`), the SQL when you ran any, the document excerpts you used, and the answer you returned.

The route below is what a correct design does. Your program has to decide the route itself. The label is here so you can check your work.

1. **SQL.** How many orders did Rahul Sharma place? Count every status.
2. **SQL.** What is the total revenue from customers in Hyderabad?
3. **SQL.** How many distinct customers have at least one order with status `pending`?
4. **Documents.** What is the refund window for a delivered order?
5. **Documents.** A customer received a Laptop Pro 14 forty-five days ago and reports a manufacturing defect. What outcomes do the policies allow, and what must support do?
6. **Hybrid.** How many distinct customers in Hyderabad have at least one pending order, and within how many business days must a pending order be dispatched?
7. **Hybrid.** What is the total revenue from products covered by the premium warranty, and how long does that warranty last?
8. **Hybrid.** How many days of annual leave does customer Rahul Sharma earn from his orders?

A correct system refuses or narrows a question when the database and the documents do not support the claim. Question 8 is one of those.
